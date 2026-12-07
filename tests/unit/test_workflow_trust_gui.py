"""GUI-level test: execute_pipeline must ask before running code from a file.

Runs the real MainWindow offscreen and replaces QMessageBox.exec_ so the test
can choose the user's answer without a visible dialog.
"""

from __future__ import annotations

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtWidgets = pytest.importorskip("PyQt5.QtWidgets")

from src.core import workflow_trust as wt  # noqa: E402
from src.core.models import WorkflowModel  # noqa: E402


class FakeConfig:
    def __init__(self):
        self.data = {}

    def get(self, key, default=None):
        return self.data.get(key, default)

    def set(self, key, value):
        self.data[key] = value


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


@pytest.fixture
def window(app, monkeypatch):
    from src.ui.window import MainWindow

    cfg = FakeConfig()
    # Isolate the trust store from the user's real ~/.vibrante_node_config.json.
    monkeypatch.setattr(wt, "_config", lambda: cfg)
    w = MainWindow()
    w._test_cfg = cfg
    yield w
    w.close()


def _scene_with_code(window, tmp_path, code="x = 1"):
    model = WorkflowModel.model_validate(
        {"nodes": [{"node_id": "python_script", "position": [0, 0],
                    "parameters": {"python_code": code}}]}
    )
    path = tmp_path / "shared.json"
    path.write_text(model.model_dump_json(), encoding="utf-8")
    view = window.add_new_workflow("shared.json")
    scene = view.scene()
    scene.from_workflow_model(model)
    scene.file_path = str(path)
    scene.loaded_from_file = str(path)
    return scene, str(path)


def _answer(monkeypatch, button_text):
    """Make every QMessageBox click the button whose text matches."""
    asked = []

    def fake_exec(box):
        asked.append(box.windowTitle())
        for b in box.buttons():
            if b.text() == button_text:
                box._clicked = b
        return 0

    monkeypatch.setattr(QtWidgets.QMessageBox, "exec_", fake_exec)
    monkeypatch.setattr(QtWidgets.QMessageBox, "clickedButton",
                        lambda box: getattr(box, "_clicked", None))
    return asked


def test_cancel_blocks_execution_and_does_not_trust(window, tmp_path, monkeypatch):
    scene, path = _scene_with_code(window, tmp_path)
    asked = _answer(monkeypatch, "Cancel")
    assert window._confirm_workflow_trust(scene) is False
    assert asked == ["Run code from this workflow?"]
    assert not wt.is_trusted(path, window._test_cfg)


def test_trust_and_run_proceeds_and_is_remembered(window, tmp_path, monkeypatch):
    scene, path = _scene_with_code(window, tmp_path)
    asked = _answer(monkeypatch, "Trust and Run")
    assert window._confirm_workflow_trust(scene) is True
    assert wt.is_trusted(path, window._test_cfg)
    # Second run: no dialog.
    assert window._confirm_workflow_trust(scene) is True
    assert len(asked) == 1


def test_execute_pipeline_is_blocked_when_cancelled(window, tmp_path, monkeypatch):
    scene, _ = _scene_with_code(window, tmp_path, code="raise SystemExit('must not run')")
    window.tabs.setCurrentIndex(window.tabs.count() - 1)
    _answer(monkeypatch, "Cancel")
    window.execute_pipeline()
    assert window._is_executing is False
    assert getattr(window, "current_executor", None) is None or not window.stop_btn.isEnabled()


def test_session_workflow_never_prompts(window, monkeypatch):
    asked = _answer(monkeypatch, "Cancel")
    view = window.add_new_workflow("untitled")
    assert window._confirm_workflow_trust(view.scene()) is True
    assert asked == []
