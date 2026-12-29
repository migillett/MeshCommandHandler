import json
import logging
import sqlite3
from datetime import UTC, datetime

from .models import Coordinates, NodeDetails, TelemetryType, ChannelDetails

logger = logging.getLogger(__name__)

sqlite3.register_adapter(dict, json.dumps)
sqlite3.register_converter("JSON", lambda b: json.loads(b.decode("utf-8")))


class CommandDatabase:
    def __init__(self, filename: str = ":memory:") -> None:
        self.conn = sqlite3.connect(filename, detect_types=sqlite3.PARSE_DECLTYPES)
        self.conn.row_factory = sqlite3.Row
        self.create_tables()

    def create_tables(self) -> None:
        self.conn.execute(
            """CREATE TABLE IF NOT EXISTS
            telemetry (
                node_id TEXT,
                telemetry_type TEXT,
                telemetry_value REAL,
                ts TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );"""
        )
        self.conn.execute(
            """CREATE TABLE IF NOT EXISTS
            waypoints (
                node_id TEXT,
                latitude REAL,
                longitude REAL,
                ts TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );"""
        )
        self.conn.execute(
            """CREATE TABLE IF NOT EXISTS
            rx_messages (
                node_id TEXT NOT NULL,
                message_id TEXT NOT NULL,
                message TEXT NOT NULL,
                channel TEXT DEFAULT NULL,
                hops INTEGER DEFAULT NULL,
                ts TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );"""
        )
        self.conn.execute(
            """CREATE TABLE IF NOT EXISTS
            tx_messages (
                recipient_id TEXT NOT NULL,
                reply_message_id TEXT NOT NULL,
                message TEXT NOT NULL,
                channel TEXT DEFAULT NULL,
                ts TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );"""
        )
        # always reset admin nodes on every initialization
        self.conn.executescript(
            """ CREATE TABLE IF NOT EXISTS
            node_db (
                node_id TEXT PRIMARY KEY,
                node_name TEXT,
                raw_data JSON DEFAULT NULL,
                is_monitoring BOOLEAN NOT NULL DEFAULT 0,
                is_admin BOOLEAN NOT NULL DEFAULT 0,
                last_heard INTEGER NOT NULL
            );
            UPDATE node_db SET is_admin = 0;
            """
        )
        self.conn.execute(
            """CREATE TABLE IF NOT EXISTS
            channels (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                secret TEXT DEFAULT NULL
            );"""
        )
        self.conn.commit()
        logger.info("Created DB tables")

    ### CHANNELS ###
    def insert_channels(self, channels: list[ChannelDetails]) -> None:
        """Batch upsert a list of channels into the DB in one query."""
        self.conn.executemany(
            """
            INSERT INTO channels (id, name, secret)
            VALUES (:id, :name, :secret)
            ON CONFLICT(id) DO UPDATE SET
                id = COALESCE(excluded.id, channels.id),
                name = COALESCE(excluded.name, channels.name),
                secret = COALESCE(NULL, excluded.secret, channels.secret);
            """,
            [x.model_dump(mode="json") for x in channels],
        )
        self.conn.commit()
        logger.info(f"Upserted {len(channels)} channels into db.")

    ### ADMINS ###
    def set_admin_node(self, node_id: str, enable: bool = True) -> bool:
        cursor = self.conn.cursor()
        cursor.execute(
            """
            UPDATE node_db
            SET is_admin = ?
            WHERE node_id like ?
            """,
            (enable, f"%{node_id}%"),
        )
        return cursor.rowcount > 0

    def is_admin(self, node_id: str) -> bool:
        cursor = self.conn.execute(
            """
            SELECT 1 FROM node_db
            WHERE node_id = ?
            AND is_admin = 1;
            """,
            (node_id,),
        )
        return cursor.fetchone() is not None

    ### MONITORING NODES ###
    def set_monitoring_node(
        self, node_id: str, enable_monitoring: bool = False
    ) -> None:
        self.conn.execute(
            """
            UPDATE node_db
            SET is_monitoring = ?
            WHERE node_id like ?;
            """,
            (enable_monitoring, f"%{node_id}%"),
        )
        self.conn.commit()
        logger.info(f"Set is_monitoring for node {node_id} to {enable_monitoring}")

    def is_monitoring_node(self, node_id: str) -> bool:
        cursor = self.conn.execute(
            "SELECT 1 FROM node_db WHERE node_id like ? AND is_monitoring = 1;",
            (f"%{node_id}%",),
        )
        return cursor.fetchone() is not None

    def get_monitoring_nodes(self) -> list[NodeDetails]:
        cursor = self.conn.execute("SELECT * FROM node_db WHERE is_monitoring = 1;")
        nodes = []
        for row in cursor.fetchall():
            node = NodeDetails.model_validate(dict(row))
            nodes.append(node)
        return nodes

    ### NODE DB ###
    def insert_node(self, node_details: NodeDetails) -> None:
        """Insert a node's details into the DB. Upon conflict, update."""
        self.conn.execute(
            """
            INSERT INTO node_db (node_id, node_name, raw_data, last_heard)
            VALUES (:node_id, :node_name, :raw_data, :last_heard)
            ON CONFLICT(node_id) DO UPDATE SET
                node_name  = COALESCE(excluded.node_name, node_db.node_name),
                raw_data  = COALESCE(excluded.raw_data, node_db.raw_data),
                last_heard = MAX(excluded.last_heard, node_db.last_heard)
            """,
            node_details.model_dump(mode="json"),
        )
        self.conn.commit()

    def insert_nodes(self, nodes: list[NodeDetails]) -> None:
        """Batch upsert a list of nodes into the DB in one query."""
        self.conn.executemany(
            """
            INSERT INTO node_db (node_id, node_name, raw_data, last_heard)
            VALUES (:node_id, :node_name, :raw_data, :last_heard)
            ON CONFLICT(node_id) DO UPDATE SET
                node_name  = COALESCE(excluded.node_name, node_db.node_name),
                raw_data  = COALESCE(excluded.raw_data, node_db.raw_data),
                last_heard = MAX(excluded.last_heard, node_db.last_heard)
            """,
            [x.model_dump(mode="json") for x in nodes],
        )
        self.conn.commit()
        logger.debug(f"Upserted {len(nodes)} nodes into node_db table.")

    def get_nodes(self) -> list[NodeDetails]:
        """Get a list of all nodes in the DB."""
        cursor = self.conn.execute("SELECT * FROM node_db;")
        nodes = []
        for row in cursor.fetchall():
            node = NodeDetails.model_validate(dict(row))
            nodes.append(node)
        return nodes

    def get_node_by_id(self, node_id: str) -> NodeDetails | None:
        """Retrieves node details for a node based on it's Unique ID. Returns None if not found"""
        cursor = self.conn.execute(
            "SELECT * FROM node_db WHERE node_id like ?;", (f"%{node_id}%",)
        )
        resp = cursor.fetchone()
        if resp is not None:
            node = NodeDetails.model_validate(dict(resp))
            return node
        return

    ### TELEMETRY ###
    def insert_telemetry(
        self, node_id: str, telemetry_type: TelemetryType, telemetry_value: float
    ) -> None:
        ts = datetime.now(UTC).isoformat(timespec="microseconds")
        self.conn.execute(
            """
            INSERT INTO telemetry (node_id, telemetry_type, telemetry_value, ts)
            VALUES (?, ?, ?, ?);
            """,
            (node_id, telemetry_type.value, telemetry_value, ts),
        )
        self.conn.commit()

    def get_telemetry(
        self, node_id: str, telemetry_type: TelemetryType, cutoff_ts: datetime
    ) -> list:
        cursor = self.conn.execute(
            """
            SELECT telemetry_value
            FROM telemetry
            WHERE node_id = ? AND telemetry_type = ? AND ts >= ?
            ORDER BY ts DESC;
            """,
            (
                node_id,
                telemetry_type.value,
                cutoff_ts.isoformat(timespec="microseconds"),
            ),
        )
        return [float(x[0]) for x in cursor.fetchall()]

    ### WAYPOINTS ##
    def insert_waypoint(self, node_id: str, coords: Coordinates) -> None:
        self.conn.execute(
            """
            INSERT INTO waypoints (node_id, latitude, longitude)
            VALUES (?, ?, ?);
            """,
            (node_id, coords.latitude, coords.longitude),
        )
        self.conn.commit()

    def get_waypoints(self) -> list[Coordinates]:
        cursor = self.conn.execute(
            "SELECT latitude, longitude FROM waypoints ORDER BY ts desc;"
        )
        return [Coordinates(latitude=x[0], longitude=x[1]) for x in cursor.fetchall()]

    ### MESSAGES ###
    def insert_rx_message(
        self,
        node_id: str,
        message_id: str,
        message: str,
        hops: int | None = None,
        channel: str | None = None,
    ) -> None:
        self.conn.execute(
            "INSERT INTO rx_messages (node_id, message, hops, message_id, channel) VALUES (?, ?, ?, ?, ?);",
            (node_id, message, hops, message_id, channel),
        )
        self.conn.commit()

    def insert_tx_message(
        self,
        recipient_id: str,
        reply_message_id: str,
        message: str,
        channel: str | None = None,
    ) -> None:
        self.conn.execute(
            "INSERT INTO tx_messages (recipient_id, reply_message_id, message, channel) VALUES (?, ?, ?, ?);",
            (recipient_id, reply_message_id, message, channel),
        )
        self.conn.commit()

    def close(self):
        logger.info("Closing DB connection")
        self.conn.close()
