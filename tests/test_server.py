"""A service must own its loopback port and match the requested workspace."""

import os
import socket
import tempfile
from unittest.mock import Mock

import pytest

from stock import api, base, server


def test_second_listener_is_distinct_even_when_a_server_reuses_addresses():
    with server._loopback(0) as first:
        first.listen(1)
        host, port = first.getsockname()
        assert host == "127.0.0.1"
        with socket.socket() as rival:
            rival.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            with pytest.raises(OSError):
                rival.bind((host, port))
        with server._loopback(port) as second:
            assert second.getsockname()[0] == host and second.getsockname()[1] != port


def test_stop_identity_guards(monkeypatch):
    work = base.ROOT / ".cache" / "tests"
    work.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=work) as folder:
        monkeypatch.setenv("STOCK_DATA_DIR", folder)
        monkeypatch.setenv("STOCK_OFFLINE", "1")
        signal = Mock()
        app = api.build_app(shutdown=signal).test_client()
        header = {"X-Stock": "local"}
        identity = {"pid": os.getpid(), "home": server._home_id()}
        for invalid in ({}, {**identity, "home": "wrong-dir"}, {**identity, "pid": os.getpid() + 1}):
            assert app.post("/api/stop", json=invalid, headers=header).status_code == 400
            signal.assert_not_called()
        assert app.post("/api/stop", json=identity, headers=header).json == {"ok": True}
        signal.assert_called_once_with()
