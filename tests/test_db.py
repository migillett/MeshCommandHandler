import json
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from meshcommandhandler.db import CommandDatabase
from meshcommandhandler.models import Coordinates, TelemetryType, NodeDetails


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
        "test", TelemetryType.TEMP, datetime.now(timezone.utc) - timedelta(minutes=5)
    )
    assert len(values) == total_values

    # should return no values
    no_values = db.get_telemetry(
        "test", TelemetryType.TEMP, datetime.now(timezone.utc) + timedelta(minutes=1)
    )
    assert len(no_values) == 0


def test_waypoints(db):
    assert db.get_waypoints() == []
    coords = Coordinates(latitude=1.0, longitude=2.0)
    for _ in range(10):
        db.insert_waypoint("test", coords)
    coords = db.get_waypoints()
    assert len(coords) == 10


def test_admins(db):
    db.insert_admin_node("test")
    # should not raise error if we try to commit the same admin id
    db.insert_admin_node("test")
    assert db.is_admin("test")
    assert not db.is_admin("not_admin")
    assert db.get_admins() == ["test"]


def test_monitoring(db):
    db.insert_monitoring_node("test")
    with pytest.raises(sqlite3.IntegrityError):
        db.insert_monitoring_node("test")
    assert db.is_monitoring_node("test")
    assert not db.is_monitoring_node("not_monitoring")
    assert "test" in db.get_monitoring_nodes()
    db.remove_monitoring_node("test")
    assert "test" not in db.get_monitoring_nodes()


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
    assert nodes[0].node_id =="test"
    assert nodes[0].raw_data == {"name": "test"}
    assert nodes[0].last_heard == 10

def test_insert_multiple_nodes(db):
    nodes = []
    for i in range(10):
        node = NodeDetails(
            node_id=f"test{i}", node_name=f"test{i}", raw_data={"name": f"test{i}"}, last_heard=0
        )
        nodes.append(node)
    db.insert_nodes(nodes)

    response = db.get_nodes()
    assert len(response) == 10
    assert response == nodes
