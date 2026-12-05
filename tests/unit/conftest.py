"""Shared fixtures for tests/unit — §54 Reality Intelligence (Tier 15.0+).

Hermetic network guard (T2.4):
  All unit tests run with live network I/O disabled at the transport boundary.
  The online-acquisition modules are offline-safe by design (they return empty /
  offline results when their HTTP / socket probes fail), so the guard turns the
  multi-second blocking probes (Houdini bridge 18811, Quixel Bridge 28241,
  fab.com search) into instant failures and makes test outcomes independent of
  live services, credentials, and the local network. Response data is injected
  through each module's existing `_transport` seam, which the guard does not
  touch.

  Seams (chosen so the asyncio ProactorEventLoop keeps working — do NOT patch
  socket.socket.connect/connect_ex, CPython's socketpair() dispatches through
  them and loop construction breaks on Windows):
    * urllib.request — the HTTP transport for every online-acquisition module.
    * socket.create_connection — raw TCP clients that bypass urllib.
    * hou_bridge.get_bridge — the Houdini bridge transport probe performed
      inside apply_vibrante_config(); get_bridge() is resolved lazily inside
      read_from_houdini_session(), so one patch covers all callers.
"""

import socket
import urllib.request

import pytest

from src.utils import hou_bridge


class _NetworkDisabledError(RuntimeError):
    """Raised when a unit test attempts live network I/O (T2.4 hermeticity)."""


def _block_network(*args, **kwargs):  # noqa: ANN002, ANN003
    raise _NetworkDisabledError(
        "Live network I/O is disabled in unit tests (T2.4 hermetic guard). "
        "Inject a mock at the transport boundary (e.g. `x._transport = Mock()`) "
        "or add `@pytest.mark.allow_real_network` to opt out."
    )


class _FakeOfflineBridge:
    """Stands in for a live Houdini session during unit tests (T2.4)."""

    def run_code(self, code):  # noqa: ARG002
        return {"result": {}}


@pytest.fixture(autouse=True)
def _hermetic_network_guard(monkeypatch, request):
    """Block real network I/O at the urllib / TCP / Houdini-bridge boundary.

    Opt out only when a test genuinely needs live networking:
        @pytest.mark.allow_real_network
    (No current unit test requires this.)
    """
    if request.node.get_closest_marker("allow_real_network"):
        yield
        return

    # HTTP transport boundary — all online-acquisition modules go through urllib.
    monkeypatch.setattr(urllib.request, "urlopen", _block_network)
    monkeypatch.setattr(urllib.request, "urlretrieve", _block_network)

    # Raw TCP clients that bypass urllib (second line of defense).
    monkeypatch.setattr(socket, "create_connection", _block_network)

    # Houdini bridge transport: read_from_houdini_session() resolves get_bridge()
    # lazily, so patching hou_bridge.get_bridge covers every caller (megascans
    # auth, fab/megascans scanners, MCP tools). Tests that deliberately exercise
    # the bridge with their own fake override this in their fixtures.
    monkeypatch.setattr(hou_bridge, "get_bridge", lambda: _FakeOfflineBridge())
    yield


def _asset(asset_id, name, tx, ty, tz, hx, hy, hz, ry=0.0, **extra):
    d = {
        "asset_id": asset_id, "asset_name": name,
        "tx": tx, "ty": ty, "tz": tz, "ry": ry,
        "bbox_half_x": hx, "bbox_half_y": hy, "bbox_half_z": hz,
    }
    d.update(extra)
    return d


def build_western_room_scene():
    """Canonical §54 production-ready western_room: 10×12 m room (walls at
    x=±5, z=±6), dining cluster, fireplace zone, storage corner, wall decor,
    wall-to-wall beams, real door/window in the wall planes. 19 assets."""
    return {
        "environment": "western_room",
        "room_width": 10.0, "room_height": 4.0, "room_depth": 12.0,
        "transforms": [
            # Dining zone
            _asset("table_01", "Saloon Table", 0.0, 0.375, 0.0, 1.10, 0.375, 0.65),
            _asset("chair_01", "Saloon Chair", 0.0, 0.45, 1.55, 0.25, 0.45, 0.25, ry=180.0),
            _asset("chair_02", "Saloon Chair", 0.0, 0.45, -1.55, 0.25, 0.45, 0.25, ry=0.0),
            _asset("chair_03", "Saloon Chair", 1.85, 0.45, 0.0, 0.25, 0.45, 0.25, ry=270.0),
            _asset("chair_04", "Saloon Chair", -1.85, 0.45, 0.0, 0.25, 0.45, 0.25, ry=90.0),
            _asset("bottle_01", "Whiskey Bottle", 0.3, 0.90, 0.2, 0.05, 0.15, 0.05),
            _asset("cup_01", "Tin Cup", -0.3, 0.81, 0.1, 0.05, 0.06, 0.05),
            _asset("plate_01", "Tin Plate", 0.0, 0.77, -0.3, 0.12, 0.02, 0.12),
            _asset("lantern_01", "Oil Lantern", 0.6, 0.90, -0.2, 0.10, 0.15, 0.10),
            # Fireplace zone
            _asset("fireplace_01", "Stone Fireplace", 0.0, 1.0, -5.65, 0.90, 1.0, 0.35),
            _asset("chair_05", "Saloon Chair", -1.2, 0.45, -4.6, 0.25, 0.45, 0.25, ry=131.19),
            _asset("chair_06", "Saloon Chair", 1.2, 0.45, -4.6, 0.25, 0.45, 0.25, ry=228.81),
            # Storage corner
            _asset("crate_01", "Wooden Crate", 4.3, 0.40, 5.3, 0.40, 0.40, 0.40),
            _asset("barrel_01", "Oak Barrel", 3.4, 0.45, 5.2, 0.30, 0.45, 0.30),
            # Wall decor
            _asset("poster_01", "Wanted Poster", -4.97, 1.6, 2.0, 0.02, 0.50, 0.40),
            # Structure
            _asset("beam_01", "Wooden Beam", 0.0, 3.8, -2.0, 5.0, 0.15, 0.15),
            _asset("beam_02", "Wooden Beam", 0.0, 3.8, 2.0, 5.0, 0.15, 0.15),
            _asset("door_01", "Swing Door", 0.0, 1.05, 5.97, 0.50, 1.05, 0.06),
            _asset("window_01", "Window", 4.98, 1.5, -2.0, 0.05, 0.60, 0.50),
        ],
    }


@pytest.fixture
def western_room_scene():
    return build_western_room_scene()


@pytest.fixture
def make_asset():
    return _asset
