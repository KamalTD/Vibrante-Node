"""
Engine event-sink protocol (Qt-free).

The execution engine (`NetworkExecutor`) reports node lifecycle events through
this small typed boundary instead of coupling directly to Qt's signal
machinery.  The default sink forwards each event to the engine's public Qt
signals (the QObject facade retained for the UI); a recording / headless sink
can be injected via ``NetworkExecutor(graph_manager, sink=...)`` with no
consumer of the Qt signals having to change.

This module intentionally contains **no Qt imports**, so it stays importable in
Qt-free environments (see the R3 non-Qt import probe, REGRESSION_REPORT §16).
"""

from typing import Any, Dict, Protocol
from uuid import UUID


class EngineSink(Protocol):
    """Typed callbacks matching the six public ``NetworkExecutor`` signals."""

    def on_node_started(self, node_id: UUID) -> None: ...

    def on_node_finished(self, node_id: UUID, status: str) -> None: ...

    def on_node_error(self, node_id: UUID, error_message: str) -> None: ...

    def on_node_output(self, node_id: UUID, output_data: Dict[str, Any]) -> None: ...

    def on_node_log(self, node_id: UUID, message: str, level: str) -> None: ...

    def on_execution_finished(self, success: bool) -> None: ...