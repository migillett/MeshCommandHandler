from datetime import UTC, datetime, timedelta

import pytest

from meshcommandhandler.db import CommandDatabase
from meshcommandhandler.models import (
    ChannelDetails,
    Coordinates,
    NodeDetails,
    TelemetryType,
)


@pytest.fixture
def db():
    db = CommandDatabase()
    try:
        yield db
    finally:
        db.close()


def test_telemetry(db):
    total_values = 10
    for _ in range(total_values):
        db.insert_telemetry(
            node_id="test", telemetry_type=TelemetryType.TEMP, telemetry_value=90.0
        )
    # get all values
    values = db.get_telemetry(
        "test", TelemetryType.TEMP, datetime.now(UTC) - timedelta(minutes=5)
    )
    assert len(values) == total_values

    # should return no values
    no_values = db.get_telemetry(
        "test", TelemetryType.TEMP, datetime.now(UTC) + timedelta(minutes=1)
    )
    assert len(no_values) == 0


def test_waypoints(db):
    assert db.get_waypoints() == []
    coords = Coordinates(latitude=1.0, longitude=2.0)
    for _ in range(10):
        db.insert_waypoint("test", coords)
    coords = db.get_waypoints()
    assert len(coords) == 10


def test_set_admin(db):
    db.insert_node(
        NodeDetails(node_id="test", node_name="test", raw_data={}, last_heard=0)
    )
    assert db.set_admin_node("test")
    node = db.get_node_by_id("test")
    assert node.is_admin
    assert not db.set_admin_node("not_found")


def test_monitoring(db):
    node = NodeDetails(node_id="test", node_name="test", raw_data={}, last_heard=0)
    db.insert_node(node)
    db.set_monitoring_node("test", True)
    assert db.is_monitoring_node("test")
    assert not db.is_monitoring_node("not_monitoring")
    node.is_monitoring = True
    assert db.get_monitoring_nodes() == [node]
    db.set_monitoring_node("test", False)
    assert len(db.get_monitoring_nodes()) == 0


def test_insert_node_db(db):
    node = NodeDetails(
        node_id="test", node_name="test", raw_data={"name": "test"}, last_heard=0
    )
    db.insert_node(node)

    # second entry should overwrite existing
    node.last_heard = 10
    db.insert_node(node)
    nodes = db.get_nodes()
    assert len(nodes) == 1
    assert nodes[0].node_id == "test"
    assert nodes[0].raw_data == {"name": "test"}
    assert nodes[0].last_heard == 10


def test_insert_multiple_nodes(db):
    nodes = []
    for i in range(10):
        node = NodeDetails(
            node_id=f"test{i}",
            node_name=f"test{i}",
            raw_data={"name": f"test{i}"},
            last_heard=0,
        )
        nodes.append(node)
    db.insert_nodes(nodes)

    response = db.get_nodes()
    assert len(response) == 10
    assert response == nodes


def test_select_node_by_id(db):
    node = NodeDetails(
        node_id="testasdfasdfasdf",
        node_name="test",
        raw_data={"name": "test"},
        last_heard=0,
    )
    db.insert_node(node)
    resp = db.get_node_by_id("test")
    assert resp is not None
    resp = db.get_node_by_id("fail")
    assert resp is None


def test_insert_channels(db):
    channel1 = ChannelDetails(
        id="0",
        name="test",
    )
    channel2 = ChannelDetails(
        id="2",
        name="test2",
    )
    db.insert_channels([channel1, channel2])
    # shouldn't throw errors when upserting
    channel1.name = "test3"
    db.insert_channels([channel1])
