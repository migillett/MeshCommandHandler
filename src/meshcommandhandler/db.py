import logging
import sqlite3
from datetime import datetime, timezone

from .models import TelemetryType, Coordinates

logger = logging.getLogger(__name__)


class CommandDatabase:
    def __init__(self, filename: str = ":memory:") -> None:
        self.conn = sqlite3.connect(filename)
        self.conn.row_factory = sqlite3.Row
        self.create_tables()

    def create_tables(self) -> None:
        self.conn.execute(
            """CREATE TABLE IF NOT EXISTS
            telemetry (
                node_id TEXT,
                telemetry_type TEXT,
                telemetry_value REAL,
                ts TEXT NOT NULL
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
                node_id TEXT,
                message_id TEXT,
                message TEXT,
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
                ts TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );"""
        )
        self.conn.execute(
            """CREATE TABLE IF NOT EXISTS
            admin_nodes (
                node_id TEXT NOT NULL UNIQUE,
                node_name TEXT DEFAULT NULL
            );"""
        )
        self.conn.execute(
            """CREATE TABLE IF NOT EXISTS
            monitoring_nodes (
                node_id TEXT NOT NULL UNIQUE,
                node_name TEXT DEFAULT NULL
            );"""
        )
        self.conn.commit()
        logger.info("Created DB tables")

    ### ADMINS ###
    def insert_admin_node(self, node_id: str, node_name: str | None = None) -> None:
        try:
            self.conn.execute(
                """
                INSERT INTO admin_nodes (node_id, node_name)
                VALUES (?, ?);
                """,
                (node_id, node_name),
            )
            self.conn.commit()
            logger.info(f"Added admin: {node_id}")
        except sqlite3.IntegrityError:
            logger.info(f"Admin node already added: {node_id}")

    def is_admin(self, node_id: str) -> bool:
        cursor = self.conn.execute(
            "SELECT 1 FROM admin_nodes WHERE node_id = ?", (node_id,)
        )
        return cursor.fetchone() is not None

    def get_admins(self) -> list[str]:
        cursor = self.conn.execute("SELECT * FROM admin_nodes;")
        return [str(n[0]) for n in cursor.fetchall()]

    ### MONITORING NODES ###
    def insert_monitoring_node(
        self, node_id: str, node_name: str | None = None
    ) -> None:
        self.conn.execute(
            """
            INSERT INTO monitoring_nodes (node_id, node_name)
            VALUES (?, ?);
            """,
            (node_id, node_name),
        )
        self.conn.commit()
        logger.info(f"Added monitoring node: {node_id}")

    def is_monitoring_node(self, node_id: str) -> bool:
        cursor = self.conn.execute(
            "SELECT 1 FROM monitoring_nodes WHERE node_id = ?;", (node_id,)
        )
        return cursor.fetchone() is not None

    def get_monitoring_nodes(self) -> list[str]:
        cursor = self.conn.execute("SELECT * FROM monitoring_nodes;")
        return [str(n[0]) for n in cursor.fetchall()]

    def remove_monitoring_node(self, node_id: str) -> None:
        self.conn.execute("DELETE FROM monitoring_nodes WHERE node_id = ?", (node_id,))
        self.conn.commit()

    ### TELEMETRY ###
    def insert_telemetry(
        self, node_id: str, telemetry_type: TelemetryType, telemetry_value: float
    ) -> None:
        ts = datetime.now(timezone.utc).isoformat(timespec="microseconds")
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
    ) -> None:
        self.conn.execute(
            "INSERT INTO rx_messages (node_id, message, hops, message_id) VALUES (?, ?, ?, ?);",
            (node_id, message, hops, message_id),
        )
        self.conn.commit()

    def insert_tx_message(
        self, recipient_id: str, reply_message_id: str, message: str
    ) -> None:
        self.conn.execute(
            "INSERT INTO tx_messages (recipient_id, reply_message_id, message) VALUES (?, ?, ?);",
            (recipient_id, reply_message_id, message),
        )
        self.conn.commit()

    def close(self):
        logger.info("Closing DB connection")
        self.conn.close()
