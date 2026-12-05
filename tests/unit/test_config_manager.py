"""Tests for R9: ``ConfigManager`` diagnostics go through the logging
contract instead of print-only sinks (A10).

The failure paths were previously ``print(f"Error loading config: {e}")`` /
``print(f"Error saving config: {e}")``. R9 routes them through a module logger
so a single, standard diagnostics contract covers the Qt-free util layer; the
messages must still be emitted (observability preserved) and must no longer be
written to stdout.
"""
import json
import logging

import pytest

from src.utils.config_manager import config

LOGGER = "src.utils.config_manager"


@pytest.fixture(autouse=True)
def _restore_singleton():
    """Snapshot/restore the shared singleton so tests don't leak state."""
    original_data = dict(config._data)
    original_path = config._config_path
    yield
    config._data = original_data
    config._config_path = original_path


def _records(caplog):
    return [r for r in caplog.records if r.name == LOGGER]


def test_load_error_is_logged_and_not_printed(tmp_path, caplog, capsys):
    bad = tmp_path / "config.json"
    bad.write_text("{ this is not valid json", encoding="utf-8")
    config._config_path = str(bad)

    with caplog.at_level(logging.ERROR, logger=LOGGER):
        config._load()

    assert config._data == {}
    messages = [r.getMessage() for r in _records(caplog)]
    assert any("Error loading config" in m for m in messages), messages
    assert "Error loading config" not in capsys.readouterr().out


def test_save_error_is_logged_and_not_printed(tmp_path, caplog, capsys):
    # A directory path cannot be opened as a writable file.
    target_dir = tmp_path / "not_a_file"
    target_dir.mkdir()
    config._config_path = str(target_dir)

    with caplog.at_level(logging.ERROR, logger=LOGGER):
        config._save()

    messages = [r.getMessage() for r in _records(caplog)]
    assert any("Error saving config" in m for m in messages), messages
    assert "Error saving config" not in capsys.readouterr().out


def test_valid_config_loads_without_error(tmp_path, caplog):
    good = tmp_path / "config.json"
    good.write_text(json.dumps({"gemini_api_key": "abc"}), encoding="utf-8")
    config._config_path = str(good)

    with caplog.at_level(logging.ERROR, logger=LOGGER):
        config._load()

    assert config._data == {"gemini_api_key": "abc"}
    assert not [r for r in _records(caplog) if r.levelno >= logging.ERROR]


def test_configmanager_module_has_no_print_diagnostics():
    """Guard: the A10 print-only sinks must stay removed."""
    import inspect
    import src.utils.config_manager as mod

    source = inspect.getsource(mod)
    assert "print(" not in source
