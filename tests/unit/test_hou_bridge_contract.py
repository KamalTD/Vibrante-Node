"""
Contract tests for the HouBridge JSON-RPC client (src/utils/hou_bridge.py).

Phase A inventory (transport / envelopes / errors) — see REMEDIATION_PLAN.md §9.21:

Transport
  * Loopback TCP (AF_INET/SOCK_STREAM); default 127.0.0.1:18811, port overridable
    via the VIBRANTE_HOU_PORT env var at construction time.
  * TCP_NODELAY; 30 s socket timeout; one connection per client instance, reused
    across calls; a per-instance threading.Lock serialises calls.

Request envelope (single UTF-8 JSON line terminated by b"\\n")
  * {"method": <str>, "params": <dict>, "id": <int>}; params defaults to {}.
  * id starts at 1 and increments on every call made through the instance.

Response envelope (single JSON line; the client reads up to the first b"\\n")
  * {"result": <value>, "id": <int>}  -> client returns <value>
  * {"error": <truthy>, ...}          -> client raises RuntimeError("Houdini: <error>")
  * {"error": <falsy>} / absent       -> treated as success

Errors (client-side)
  * closed connection (empty recv)    -> ConnectionError(...closed connection)
  * recv timeout (30 s)               -> ConnectionError(...timed out...) + disconnect
  * recv OSError                      -> ConnectionError(...recv error...) + disconnect
  * send BrokenPipe/Reset/OSError     -> reconnect once + retry; retry failure
                                         -> ConnectionError(...reconnect failed...)
  * malformed JSON response line      -> json.JSONDecodeError (propagates)

Per-method return envelopes are taken from AGENTS.md §3.2 / §6.6 and the
counterpart server plugins/houdini/houdini/scripts/python/vibrante_hou_server.py.

The client is driven against an in-process loopback stub server (no Houdini, no
live bridge). Transport-failure paths that a real socket cannot produce
deterministically are exercised via monkeypatched socket subclasses. This module
performs loopback-only I/O; the conftest hermetic guard (which blocks external
urllib / socket.create_connection) deliberately does not patch socket.socket.
"""

from __future__ import annotations

import json
import socket
import threading
import time

import pytest

from src.utils import hou_bridge
from src.utils.hou_bridge import HouBridge


# ---------------------------------------------------------------------------
# Loopback stub server implementing the documented protocol
# ---------------------------------------------------------------------------

class _StubServer:
    """Minimal newline-delimited JSON-RPC server for the bridge client."""

    def __init__(self, responder=None):
        # responder(request: dict) -> bytes (a full response line) | None (close)
        self._responder = responder or (lambda req: _ok(req, None))
        self.requests: list[dict] = []
        self.raw_lines: list[bytes] = []
        self.connections = 0
        self._closed = threading.Event()
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind(("127.0.0.1", 0))
        self._sock.listen(5)
        self.port = self._sock.getsockname()[1]
        self._thread = threading.Thread(target=self._accept_loop, daemon=True)
        self._thread.start()

    def _accept_loop(self):
        while not self._closed.is_set():
            try:
                conn, _addr = self._sock.accept()
            except OSError:
                break
            self.connections += 1
            self._handle(conn)

    def _handle(self, conn):
        buf = b""
        try:
            while True:
                try:
                    chunk = conn.recv(4096)
                except OSError:
                    break
                if not chunk:
                    break
                buf += chunk
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    if not line.strip():
                        continue
                    self.raw_lines.append(line)
                    request = json.loads(line.decode("utf-8"))
                    self.requests.append(request)
                    response = self._responder(request)
                    if response is None:
                        return
                    try:
                        conn.sendall(response)
                    except OSError:
                        return
        finally:
            try:
                conn.close()
            except OSError:
                pass

    def close(self):
        self._closed.set()
        try:
            self._sock.close()
        except OSError:
            pass


def _line(obj) -> bytes:
    """Encode an object as a newline-terminated UTF-8 JSON frame."""
    return json.dumps(obj).encode("utf-8") + b"\n"


def _ok(request, result=None) -> bytes:
    """Success envelope in the shape the Houdini server emits."""
    return _line({"result": result, "id": request.get("id")})


def _error(request, message: str) -> bytes:
    """Error envelope in the shape the Houdini server emits."""
    return _line({"error": message, "id": request.get("id")})


@pytest.fixture
def stub_server():
    servers: list[_StubServer] = []

    def _make(responder=None):
        server = _StubServer(responder)
        servers.append(server)
        return server

    yield _make

    for server in servers:
        server.close()


def _client(server, **kwargs) -> HouBridge:
    return HouBridge(host="127.0.0.1", port=server.port, **kwargs)


# ---------------------------------------------------------------------------
# Request envelope construction
# ---------------------------------------------------------------------------

def test_request_envelope_shape_and_defaults(stub_server):
    server = stub_server(lambda req: _ok(req, None))
    bridge = _client(server)
    bridge.ping()

    assert len(server.requests) == 1
    request = server.requests[0]
    assert set(request.keys()) == {"method", "params", "id"}
    assert request["method"] == "ping"
    assert request["params"] == {}
    assert request["id"] == 1


def test_request_ids_increment_and_connection_is_reused(stub_server):
    server = stub_server(lambda req: _ok(req, {"ok": True}))
    bridge = _client(server)
    for _ in range(3):
        bridge.ping()

    assert [r["id"] for r in server.requests] == [1, 2, 3]
    assert bridge._id == 3
    # All three calls travelled over the single reused connection.
    assert server.connections == 1
    assert bridge._sock is not None


def test_wire_frame_is_utf8_json(stub_server):
    server = stub_server(lambda req: _ok(req, None))
    bridge = _client(server)
    bridge.set_parm("/obj/n", "snippet", "h\u00e9llo w\u00f6rld")

    raw = server.raw_lines[0]
    decoded = json.loads(raw.decode("utf-8"))
    assert decoded["method"] == "set_parm"
    assert decoded["params"]["value"] == "h\u00e9llo w\u00f6rld"


def test_falsy_params_normalise_to_empty_dict(stub_server):
    server = stub_server(lambda req: _ok(req, None))
    bridge = _client(server)
    bridge._send("ping")
    bridge._send("ping", None)
    bridge._send("ping", {})
    assert [r["params"] for r in server.requests] == [{}, {}, {}]


# ---------------------------------------------------------------------------
# Per-method request params (arguments -> JSON params)
# ---------------------------------------------------------------------------

PARAM_CASES = [
    ("ping", (), {}, {}),
    ("create_node", ("/obj", "geo", "g"), {}, {"parent": "/obj", "type": "geo", "name": "g"}),
    ("create_node", ("/obj", "geo"), {}, {"parent": "/obj", "type": "geo", "name": ""}),
    ("delete_node", ("/obj/n",), {}, {"path": "/obj/n"}),
    ("set_parm", ("/obj/n", "tx", 1.0), {}, {"node": "/obj/n", "parm": "tx", "value": 1.0}),
    ("get_parm", ("/obj/n", "tx"), {}, {"node": "/obj/n", "parm": "tx"}),
    ("set_parms", ("/obj/n", {"tx": 1.0}), {}, {"node": "/obj/n", "parms": {"tx": 1.0}}),
    ("get_parms", ("/obj/n",), {}, {"node": "/obj/n"}),
    ("connect_nodes", ("a", "b"), {}, {"from": "a", "to": "b", "output": 0, "input": 0}),
    ("connect_nodes", ("a", "b"), {"output": 2, "input_idx": 3},
     {"from": "a", "to": "b", "output": 2, "input": 3}),
    ("cook_node", ("/obj/n",), {}, {"path": "/obj/n", "force": False}),
    ("cook_node", ("/obj/n", True), {}, {"path": "/obj/n", "force": True}),
    ("run_code", ("result = 1",), {}, {"code": "result = 1"}),
    ("scene_info", (), {}, {}),
    ("node_info", ("/obj/n",), {}, {"path": "/obj/n"}),
    ("children", (), {}, {"path": "/obj"}),
    ("children", ("/obj/g",), {}, {"path": "/obj/g"}),
    ("node_exists", ("/obj/n",), {}, {"path": "/obj/n"}),
    ("set_display_flag", ("/obj/n",), {}, {"path": "/obj/n", "on": True}),
    ("set_display_flag", ("/obj/n", False), {}, {"path": "/obj/n", "on": False}),
    ("set_render_flag", ("/obj/n",), {}, {"path": "/obj/n", "on": True}),
    ("layout_children", (), {}, {"path": "/obj"}),
    ("save_hip", (), {}, {"path": ""}),
    ("save_hip", ("/tmp/x.hip",), {}, {"path": "/tmp/x.hip"}),
    ("set_expression", ("/obj/n", "tx", "sin($F)"), {},
     {"node": "/obj/n", "parm": "tx", "expression": "sin($F)", "language": "hscript"}),
    ("set_expression", ("/obj/n", "tx", "hou.frame()"), {"language": "python"},
     {"node": "/obj/n", "parm": "tx", "expression": "hou.frame()", "language": "python"}),
    ("set_keyframe", ("/obj/n", "tx", 12, 1.5), {},
     {"node": "/obj/n", "parm": "tx", "frame": 12, "value": 1.5}),
    ("set_frame", (12,), {}, {"frame": 12}),
    ("set_playback_range", (1, 240), {}, {"start": 1, "end": 240}),
    ("get_completions", (), {}, {"prefix": ""}),
    ("get_completions", ("hou.",), {}, {"prefix": "hou."}),
    ("get_selection", (), {}, {}),
    ("network_summary", ("/obj",), {}, {"path": "/obj"}),
    ("call", ("node('/obj').createNode", "geo"), {},
     {"path": "node('/obj').createNode", "args": ["geo"], "kwargs": {}}),
    ("call", ("a.b", 1, 2), {"x": 3}, {"path": "a.b", "args": [1, 2], "kwargs": {"x": 3}}),
]


@pytest.mark.parametrize("method,args,kwargs,expected_params", PARAM_CASES)
def test_request_params_mapping(stub_server, method, args, kwargs, expected_params):
    server = stub_server(lambda req: _ok(req, None))
    bridge = _client(server)
    getattr(bridge, method)(*args, **kwargs)

    request = server.requests[0]
    assert request["method"] == method
    assert request["params"] == expected_params


# ---------------------------------------------------------------------------
# Per-method result passthrough (documented envelopes)
# ---------------------------------------------------------------------------

RETURN_CASES = [
    ("ping", (), {"status": "ok", "version": "20.5.100"}),
    ("create_node", ("/obj", "geo", "g"), {"path": "/obj/g", "name": "g", "type": "geo"}),
    ("delete_node", ("/obj/g",), {"deleted": "/obj/g"}),
    ("set_parm", ("/obj/g", "tx", 1.0), {"set": True}),
    ("get_parm", ("/obj/g", "tx"), {"value": 1.0}),
    ("set_parms", ("/obj/g", {"tx": 1.0, "ty": 2.0}), {"set": True, "count": 2}),
    ("get_parms", ("/obj/g",), {"tx": 1.0, "ty": 2.0}),
    ("connect_nodes", ("a", "b"), {"connected": True}),
    ("cook_node", ("/obj/g",), {"cooked": True}),
    ("run_code", ("result = 42",), {"result": 42}),
    ("scene_info", (), {"hip_file": "/t.hip", "hip_name": "t.hip",
                        "houdini_version": "20.5.100", "fps": 24.0,
                        "frame": 1.0, "frame_range": [1, 240]}),
    ("node_info", ("/obj/g",), {"path": "/obj/g", "name": "g", "type": "geo",
                                "category": "Object", "input_connectors": 0,
                                "output_connectors": 1, "inputs": [None],
                                "outputs": ["/obj/g/out1"], "children": ["box1"]}),
    ("children", ("/obj",), [{"name": "g", "type": "geo", "path": "/obj/g"}]),
    ("node_exists", ("/obj/g",), {"exists": True}),
    ("set_display_flag", ("/obj/g",), {"set": True}),
    ("set_render_flag", ("/obj/g",), {"set": True}),
    ("layout_children", ("/obj",), {"done": True}),
    ("save_hip", (), {"saved": "/t.hip"}),
    ("set_expression", ("/obj/g", "tx", "sin($F)"), {"set": True}),
    ("set_keyframe", ("/obj/g", "tx", 12, 1.5), {"set": True}),
    ("set_frame", (12,), {"frame": 12.0}),
    ("set_playback_range", (1, 240), {"start": 1, "end": 240}),
    ("get_completions", (), ["eval", "frame", "node"]),
    ("network_summary", ("/obj",), [{"name": "g", "type": "geo",
                                     "path": "/obj/g", "category": "Object"}]),
    ("call", ("hou.fps",), 24.0),
]


@pytest.mark.parametrize("method,args,result", RETURN_CASES)
def test_result_passthrough_matches_documented_envelope(stub_server, method, args, result):
    server = stub_server(lambda req: _ok(req, result))
    bridge = _client(server)
    returned = getattr(bridge, method)(*args)

    assert returned == result
    assert type(returned) is type(result)


# ---------------------------------------------------------------------------
# get_selection client-side normalisation (always a list of str)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("result,expected", [
    ({"paths": ["/obj/a", "/obj/b"]}, ["/obj/a", "/obj/b"]),
    ({"paths": []}, []),
    ({"paths": None}, []),
    ({}, []),
    (["/obj/a"], ["/obj/a"]),
    (None, []),
])
def test_get_selection_normalises_to_list(stub_server, result, expected):
    server = stub_server(lambda req: _ok(req, result))
    bridge = _client(server)
    returned = bridge.get_selection()

    assert returned == expected
    assert isinstance(returned, list)
    assert server.requests[0]["method"] == "get_selection"


# ---------------------------------------------------------------------------
# Error envelopes
# ---------------------------------------------------------------------------

def test_error_envelope_raises_runtime_error(stub_server):
    server = stub_server(lambda req: _error(req, "ValueError: Node not found: /obj/x"))
    bridge = _client(server)
    with pytest.raises(RuntimeError) as excinfo:
        bridge.delete_node("/obj/x")
    assert str(excinfo.value) == "Houdini: ValueError: Node not found: /obj/x"


def test_error_envelope_with_traceback_text(stub_server):
    message = "KeyError: 'type'\nTraceback (most recent call last):\n  File ..."
    server = stub_server(lambda req: _error(req, message))
    bridge = _client(server)
    with pytest.raises(RuntimeError) as excinfo:
        bridge.create_node("/obj", "geo")
    assert str(excinfo.value) == f"Houdini: {message}"


def test_falsy_error_is_not_raised(stub_server):
    server = stub_server(lambda req: _line({"error": "", "result": {"ok": True}, "id": req.get("id")}))
    bridge = _client(server)
    assert bridge.ping() == {"ok": True}


def test_missing_result_returns_none(stub_server):
    server = stub_server(lambda req: _line({"id": req.get("id")}))
    bridge = _client(server)
    assert bridge.ping() is None


def test_extra_response_fields_are_ignored(stub_server):
    server = stub_server(lambda req: _line({"result": {"ok": True}, "id": req.get("id"),
                                            "meta": {"took": 1}}))
    bridge = _client(server)
    assert bridge.scene_info() == {"ok": True}


def test_response_id_is_not_correlated(stub_server):
    # The per-instance lock keeps calls single-in-flight, so the client does not
    # validate the response id against the request id.
    server = stub_server(lambda req: _line({"result": "ignored-id", "id": 9999}))
    bridge = _client(server)
    assert bridge.ping() == "ignored-id"


def test_malformed_json_response_raises_decode_error(stub_server):
    server = stub_server(lambda req: b"{not valid json}\n")
    bridge = _client(server)
    with pytest.raises(json.JSONDecodeError):
        bridge.ping()


def test_non_dict_response_raises_attribute_error(stub_server):
    # Pinned current behaviour: a bare JSON array carries neither the documented
    # {"result": ...} nor {"error": ...} envelope, so `response.get` raises
    # AttributeError. The Houdini server always sends a wrapped dict.
    server = stub_server(lambda req: b"[1, 2, 3]\n")
    bridge = _client(server)
    with pytest.raises(AttributeError):
        bridge.ping()


def test_unknown_method_error_is_surfaced(stub_server):
    def responder(req):
        return _error(req, f"Unknown method: {req.get('method', '')}")

    server = stub_server(responder)
    bridge = _client(server)
    with pytest.raises(RuntimeError) as excinfo:
        bridge._send("definitely_not_a_method")
    assert str(excinfo.value) == "Houdini: Unknown method: definitely_not_a_method"


# ---------------------------------------------------------------------------
# Transport lifecycle
# ---------------------------------------------------------------------------

def test_server_closing_connection_raises_connection_error(stub_server):
    server = stub_server(lambda req: None)  # close without replying
    bridge = _client(server)
    with pytest.raises(ConnectionError) as excinfo:
        bridge.ping()
    assert "closed connection" in str(excinfo.value)


def test_connect_is_idempotent(stub_server):
    server = stub_server(lambda req: _ok(req, None))
    bridge = _client(server)
    bridge.ping()  # forces the accept + a round trip
    assert server.connections == 1

    first = bridge._sock
    bridge.connect()
    assert bridge._sock is first

    bridge.ping()
    assert server.connections == 1


def test_disconnect_is_safe_and_nullifies_socket(stub_server):
    server = stub_server(lambda req: _ok(req, None))
    bridge = _client(server)

    bridge.disconnect()  # never connected -> safe
    assert bridge._sock is None

    bridge.ping()
    assert bridge._sock is not None

    bridge.disconnect()
    assert bridge._sock is None


def test_send_broken_pipe_reconnects_and_retries_once(monkeypatch, stub_server):
    server = stub_server(lambda req: _ok(req, {"ok": True}))
    real_socket = socket.socket
    calls = {"sendall": 0}

    class _FirstSendFails(real_socket):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self._is_client = False

        def connect(self, *args, **kwargs):
            self._is_client = True
            return super().connect(*args, **kwargs)

        def sendall(self, data):
            if self._is_client:
                calls["sendall"] += 1
                if calls["sendall"] == 1:
                    raise BrokenPipeError("simulated peer close")
            return super().sendall(data)

    monkeypatch.setattr(socket, "socket", _FirstSendFails)
    bridge = _client(server)
    assert bridge._send("ping") == {"ok": True}
    assert calls["sendall"] == 2  # first attempt failed, retry succeeded
    assert bridge._sock is not None


def test_send_failure_after_reconnect_raises_connection_error(monkeypatch, stub_server):
    server = stub_server(lambda req: _ok(req, None))
    real_socket = socket.socket

    class _AlwaysFails(real_socket):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self._is_client = False

        def connect(self, *args, **kwargs):
            self._is_client = True
            return super().connect(*args, **kwargs)

        def sendall(self, data):
            if self._is_client:
                raise BrokenPipeError("always fails")
            return super().sendall(data)

    monkeypatch.setattr(socket, "socket", _AlwaysFails)
    bridge = _client(server)
    with pytest.raises(ConnectionError) as excinfo:
        bridge._send("ping")
    assert "reconnect failed" in str(excinfo.value)


def test_recv_oserror_raises_connection_error_and_disconnects(monkeypatch, stub_server):
    server = stub_server(lambda req: _ok(req, None))
    real_socket = socket.socket

    class _RecvFails(real_socket):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self._is_client = False

        def connect(self, *args, **kwargs):
            self._is_client = True
            return super().connect(*args, **kwargs)

        def recv(self, *args, **kwargs):
            if self._is_client:
                raise OSError("simulated recv failure")
            return super().recv(*args, **kwargs)

    monkeypatch.setattr(socket, "socket", _RecvFails)
    bridge = _client(server)
    with pytest.raises(ConnectionError) as excinfo:
        bridge._send("ping")
    assert "recv error" in str(excinfo.value)
    assert bridge._sock is None


def test_recv_timeout_raises_connection_error_and_disconnects(monkeypatch, stub_server):
    def slow_responder(req):
        time.sleep(1.5)
        return _ok(req, None)

    server = stub_server(slow_responder)
    real_socket = socket.socket
    created = []

    class _Tracking(real_socket):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self._is_client = False

        def connect(self, *args, **kwargs):
            self._is_client = True
            created.append(self)
            return super().connect(*args, **kwargs)

    monkeypatch.setattr(socket, "socket", _Tracking)
    bridge = _client(server)
    bridge.connect()
    created[-1].settimeout(0.2)  # shorten the 30 s default for a fast test

    with pytest.raises(ConnectionError) as excinfo:
        bridge._send("ping")
    assert "timed out" in str(excinfo.value)
    assert bridge._sock is None


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

def test_port_resolution(monkeypatch):
    monkeypatch.setenv("VIBRANTE_HOU_PORT", "12345")
    assert HouBridge().port == 12345
    assert HouBridge(port=9999).port == 9999

    monkeypatch.delenv("VIBRANTE_HOU_PORT")
    assert hou_bridge.DEFAULT_PORT == 18811
    assert HouBridge().port == hou_bridge.DEFAULT_PORT
