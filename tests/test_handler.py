import operator
from datetime import timedelta, datetime
from unittest.mock import patch

import pytest

from meshcommandhandler import MeshCommandHandler
from meshcommandhandler.models import NodeDetails, TelemetryType, TelemetryCheckStatus


@pytest.fixture
def handler() -> MeshCommandHandler:
    return MeshCommandHandler()


def test_info(handler: MeshCommandHandler) -> None:
    # commands should have spaces stripped, check both
    for m in ["!i", " !i ", "!I"]:
        response = handler.handle_message(m, sender_id="test", message_id="id")
        assert response is not None


def test_help(handler: MeshCommandHandler) -> None:
    response = handler.handle_message("!h", sender_id="test", message_id="id")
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
    response = handler.handle_message("!hello", sender_id="test", message_id="id")
    assert response is None

    # do not respond when listen_only is True
    response = handler.handle_message(
        "!h", sender_id="test", message_id="no", listen_only=True
    )
    assert response is None


def test_test_message(handler: MeshCommandHandler) -> None:
    msg = "test"
    resp = handler.handle_message(msg, sender_id="test ", message_id="id")
    assert resp.message == "Test message received: test"
    resp = handler.handle_message(msg, sender_id="test ", message_id="id", hops=6)
    assert resp.message == "Test message heard 6 hops away"

    # reply only if len(msg) == 1
    msg = "test message"
    resp = handler.handle_message(msg, sender_id="test ", message_id="id")
    assert resp is None


def test_waypoints(handler: MeshCommandHandler) -> None:
    # invalid input. must be 0.0,0.0
    resp = handler.handle_message("!w 0.000, 0.000", "test", "id")
    assert resp.message == "Invalid input"

    # not a float
    resp = handler.handle_message("!w 33.7449682,notafloat", "test", "id")
    assert resp.message == "Invalid input"

    # out of bounds
    resp = handler.handle_message("!w 100.00,-200.00", "test", "id")
    assert resp.message == "Invalid input"

    # not defined yet
    resp = handler.handle_message("!w", "test", "id")
    assert resp.message == "No coordinates defined"

    # missing ','
    resp = handler.handle_message("!w 33.7449682", "test", "id")
    assert resp.message == "Invalid input"

    # happy path
    resp = handler.handle_message("!w 33.74496821234,-84.38990781234", "test", "id")
    assert resp.message == "Waypoint accepted"
    # round to 6 decimal places
    resp = handler.handle_message("!w", "test", "id")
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

        resp = handler.handle_message("!cmd cmd1", "not admin", "id")
        assert resp.message == "Unauthorized"
        handler.db.insert_node(
            NodeDetails(node_id="admin", node_name="admin", raw_data={}, last_heard=0)
        )
        handler.db.set_admin_node("admin")
        resp = handler.handle_message("!cmd cmd1", "not admin", "id")
        assert resp.message == "Unauthorized"
        resp = handler.handle_message("!cmd list", "admin", "id")
        assert resp.message == "cmd1\ncmd2"
        resp = handler.handle_message("!cmd cmd1", "admin", "id")
        assert resp.message == "Command executed successfully."
        mock_fetch.assert_called_once()


def test_monitoring(handler: MeshCommandHandler) -> None:
    resp = handler.handle_message("!m", "test", "id")
    assert resp.message == "Unauthorized"

    handler.db.insert_node(
        NodeDetails(node_id="admin", node_name="admin", raw_data={}, last_heard=0)
    )
    handler.db.set_admin_node("admin")

    # HELP
    resp = handler.handle_message("!m", "admin", "id")
    assert resp.message == "Commands:\nadd, rm, list, check"

    # LIST
    resp = handler.handle_message("!m list", "admin", "id")
    assert resp.message == "No monitoring nodes configured"

    test1 = NodeDetails(
        node_id="test1",
        node_name="test1 name",
        raw_data={"name": "test1"},
        is_admin=False,
        is_monitoring=False,
        last_heard=0,
    )
    test2 = NodeDetails(
        node_id="test2",
        node_name="test2 name",
        raw_data={"name": "test2"},
        is_admin=False,
        is_monitoring=False,
        last_heard=int((datetime.now() - timedelta(hours=30)).timestamp()),
    )
    test3 = NodeDetails(
        node_id="test3",
        node_name="test3 name",
        raw_data={"name": "test3"},
        is_admin=False,
        is_monitoring=False,
        last_heard=0,
    )

    handler.db.insert_nodes([test1, test2, test3])

    # ADD
    resp = handler.handle_message("!m add", "admin", "id")
    assert resp.message == "Must include one node ID with add command"
    resp = handler.handle_message("!m add test1", "admin", "id")
    assert resp.message == "Now monitoring: test1 name"
    # only accept one node id
    resp = handler.handle_message("!m add test2 test3", "admin", "id")
    assert resp.message == "Now monitoring: test2 name"
    resp = handler.db.get_monitoring_nodes()
    test1.is_monitoring = True
    test2.is_monitoring = True
    assert resp == [test1, test2]
    resp = handler.handle_message("!m add notfound", "admin", "id")
    assert resp.message == "Node not found in local DB: notfound"

    # REMOVE
    resp = handler.handle_message("!m rm", "admin", "id")
    assert resp.message == "Must include one node ID with rm command"
    resp = handler.handle_message("!m rm test1", "admin", "id")
    assert resp.message == "No longer monitoring: test1"
    resp = handler.handle_message("!m rm notfound", "admin", "id")
    assert resp.message == "Node not found in local DB: notfound"
    resp = handler.handle_message("!m list", "admin", "id")
    test2.is_monitoring = True
    assert handler.db.get_monitoring_nodes() == [test2]

    # CHECK
    resp = handler.handle_message("!m check", "admin", "id")
    assert resp.message == "test2 name:\n ⚠️ Offline 30.0 hours"
    test2.last_heard = int(datetime.now().timestamp())
    handler.db.insert_node(test2)
    resp = handler.handle_message("!m check", "admin", "id")
    assert resp.message == "test2 name:\n ✔️ Heard recently"


def test_handle_telemetry(handler: MeshCommandHandler) -> None:
    handler.db.insert_node(
        NodeDetails(node_id="test", node_name="test", raw_data={}, last_heard=0)
    )
    handler.db.set_monitoring_node("test", True)
    # not monitoring, ignore
    resp = handler.handle_telemetry("test2", TelemetryType.TEMP, 70.0)
    assert not resp

    # monitoring, allow
    for _ in range(10):
        resp = handler.handle_telemetry("test", TelemetryType.TEMP, 70.0)
        assert resp

    # average of values less than cutoff of 80 should throw error
    # mean([70, ...]) < 80 = BAD
    resp = handler.telemetry_check(
        node_id="test",
        telemetry_type=TelemetryType.TEMP,
        cutoff_value=80.0,
        operator_compare=operator.lt,
        lookback_time=timedelta(),
    )
    assert resp == TelemetryCheckStatus.BAD

    # average of values greater than cutoff of 80 should NOT throw
    # mean([70, ...]) !> 80 = GOOD
    resp = handler.telemetry_check(
        node_id="test",
        telemetry_type=TelemetryType.TEMP,
        cutoff_value=80.0,
        operator_compare=operator.gt,
        lookback_time=timedelta(),
    )
    assert resp == TelemetryCheckStatus.GOOD

    resp = handler.telemetry_check(
        node_id="test",
        telemetry_type=TelemetryType.TEMP,
        cutoff_value=80.0,
        operator_compare=operator.gt,
        lookback_time=timedelta(days=-1),
    )
    assert resp == TelemetryCheckStatus.NOT_ENOUGH_DATA
