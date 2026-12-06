from unittest.mock import patch

import pytest

from meshcommandhandler import MeshCommandHandler
from meshcommandhandler.models import TelemetryType


@pytest.fixture
def handler() -> MeshCommandHandler:
    return MeshCommandHandler()


def test_info(handler: MeshCommandHandler) -> None:
    # commands should have spaces stripped, check both
    for m in ["!i", " !i ", "!I"]:
        response = handler.handle_message(m, sender_id="test")
        assert response is not None


def test_help(handler: MeshCommandHandler) -> None:
    response = handler.handle_message("!h", sender_id="test")
    assert (
        response.message
        == """!w: Get/Set waypoints
!cmd: Run CLI commands
!m: Monitor node id
!i: Pkg info
!h: Help menu"""
    )


def test_no_command(handler: MeshCommandHandler) -> None:
    # Bad command that has no response
    response = handler.handle_message("!hello", sender_id="test")
    assert response is None


def test_test_message(handler: MeshCommandHandler) -> None:
    msg = "test"
    resp = handler.handle_message(msg, sender_id="test ")
    assert resp.message == "Test message received: test"
    resp = handler.handle_message(msg, sender_id="test ", hops=6)
    assert resp.message == "Test message heard 6 hops away"

    # reply only if len(msg) == 1
    msg = "test message"
    resp = handler.handle_message(msg, sender_id="test ")
    assert resp is None


def test_waypoints(handler: MeshCommandHandler) -> None:
    # invalid input. must be 0.0,0.0
    resp = handler.handle_message("!w 0.000, 0.000", "test")
    assert resp.message == "Invalid input"

    # not a float
    resp = handler.handle_message("!w 33.7449682,notafloat", "test")
    assert resp.message == "Invalid input"

    # out of bounds
    resp = handler.handle_message("!w 100.00,-200.00", "test")
    assert resp.message == "Invalid input"

    # not defined yet
    resp = handler.handle_message("!w", "test")
    assert resp.message == "No coordinates defined"

    # missing ','
    resp = handler.handle_message("!w 33.7449682", "test")
    assert resp.message == "Invalid input"

    # happy path
    resp = handler.handle_message("!w 33.74496821234,-84.38990781234", "test")
    assert resp.message == "Waypoint accepted"
    resp = handler.handle_message("!w", "test")
    # round to 6 decimal places
    assert resp.message == "33.744968,-84.389908"
    assert resp.user_id == "test"


def test_commands(handler: MeshCommandHandler) -> None:
    with patch.object(
        MeshCommandHandler, "_run_subprocess", return_value="command run"
    ) as mock_fetch:
        handler._load_commands("tests/filenothere.json")
        assert handler._commands == {}

        handler._load_commands("tests/test_cmds.json")
        assert handler._commands == {"cmd1": "test command", "cmd2": "test2"}

        resp = handler.handle_message("!cmd cmd1", "not admin")
        assert resp.message == "Unauthorized"

        handler._admins = ["admin"]
        resp = handler.handle_message("!cmd cmd1", "not admin")
        assert resp.message == "Unauthorized"
        resp = handler.handle_message("!cmd list", "admin")
        assert resp.message == "cmd1,cmd2"
        resp = handler.handle_message("!cmd cmd1", "admin")
        assert resp.message == "Command executing..."
        mock_fetch.assert_called_once()


def test_monitoring(handler: MeshCommandHandler) -> None:
    resp = handler.handle_message("!m", "test")
    assert resp.message == "Unauthorized"

    handler._admins = {"admin"}

    # HELP
    resp = handler.handle_message("!m", "admin")
    assert resp.message.startswith("Available commands:\n")

    # LIST
    resp = handler.handle_message("!m list", "admin")
    assert resp.message == "No monitoring nodes configured"

    # ADD
    resp = handler.handle_message("!m add", "admin")
    assert resp.message == "Must include node ID with command"
    resp = handler.handle_message("!m add test1", "admin")
    assert resp.message == "Now monitoring: test1"
    resp = handler.handle_message("!m add test2 test3", "admin")
    assert handler._monitoring == {"test1", "test2", "test3"}
    assert "test1" in resp.message
    assert "test2" in resp.message
    assert "test3" in resp.message

    # REMOVE
    resp = handler.handle_message("!m rm", "admin")
    assert resp.message == "Must include node ID with command"
    resp = handler.handle_message("!m rm test1", "admin")
    assert resp.message == "No longer monitoring: test1"
    resp = handler.handle_message("!m rm notfound", "admin")
    assert resp.message == "Node not found: notfound"
    resp = handler.handle_message("!m rm notfound notfound2", "admin")
    assert resp.message == "Node not found: notfound"
    resp = handler.handle_message("!m list", "admin")
    assert handler._monitoring == {"test2", "test3"}


def test_handle_telemetry(handler: MeshCommandHandler) -> None:
    handler._monitoring = {"test"}
    # not monitoring, ignore
    resp = handler.handle_telemetry("test2", TelemetryType.TEMP, 70.0)
    assert not resp

    # monitoring, allow
    for _ in range(handler._telemetry_limit + 10):
        resp = handler.handle_telemetry("test", TelemetryType.TEMP, 70.0)
        assert resp
    # only save the past n items
    assert len(handler._telemetry_data[TelemetryType.TEMP]) == handler._telemetry_limit
