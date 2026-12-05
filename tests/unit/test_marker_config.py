"""P6-R5 - pytest marker hygiene: the custom marker is registered and wired.

``allow_real_network`` is the T2.4 hermetic-network opt-out read by
``tests/unit/conftest.py::_hermetic_network_guard``. P6-R5 registers it in
``pytest.ini`` and turns on ``--strict-markers``; this file proves the marker is
both declared and *accepted* (applying it under strict mode must not raise).
"""
import pytest


def test_allow_real_network_marker_is_registered(pytestconfig):
    registered = {
        entry.split(":", 1)[0].strip()
        for entry in pytestconfig.getini("markers")
        if entry.strip()
    }
    assert "allow_real_network" in registered


@pytest.mark.allow_real_network
def test_allow_real_network_marker_is_accepted_and_observable(request):
    # Applying the marker under --strict-markers proves it is registered, and the
    # T2.4 guard resolves it via get_closest_marker (the opt-out path is wired).
    assert request.node.get_closest_marker("allow_real_network") is not None
