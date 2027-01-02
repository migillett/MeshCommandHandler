import inspect
import logging
import operator
import re
import subprocess
from collections.abc import Callable
from datetime import datetime, timedelta
from json import load
from os import path
from statistics import mean

from meshcommandhandler import __version__

from .db import CommandDatabase
from .models import (
    Coordinates,
    TelemetryType,
    UserResponse,
    NodeDetails,
    TelemetryCheckStatus,
)

logger = logging.getLogger(__name__)


class MeshCommandHandler:
    def __init__(
        self,
        command_prefix: str = "!",
        commands_json: str | None = None,
        db_path: str = ":memory:",
    ) -> None:

        self._prefix = command_prefix
        self._version = __version__
        self._url = "https://github.com/migillett/MeshCommandHandler"
        logger.info(f"Message Handler v{self._version} Initialized")

        self.db = CommandDatabase(db_path)

        self._commands: dict = {}
        self._load_commands(json_path=commands_json)

    def _load_commands(self, json_path: str | None = None) -> None:
        if json_path is None:
            logger.info("Commands JSON path not defined. Unable to load.")
        elif path.exists(json_path):
            with open(path.join(json_path), "r") as json_file:
                self._commands = load(json_file)
                logger.info(f"Loaded commands: {self._commands}")
        else:
            logger.info(f"Unable to load commands JSON file: {json_path}")

    def _prepare_message(self, message: str) -> list[str]:
        msg = re.sub(r"[^ -~]", "", message.strip())
        return [w.lower() for w in msg.split()]

    def _rejoin_msg(self, message_list: list[str]) -> str:
        return " ".join(message_list).strip()

    def _is_test(self, msg: list[str]) -> bool:
        return len(msg) == 1 and msg[0] in ["test", "testing", "ping"]

    def _run_subprocess(self, cmd: list[str]) -> bool:
        logger.info(f"Executing cmd: {cmd}")
        with open(f"./{datetime.now().timestamp()}_cmd.log", "w") as log_file:
            result = subprocess.Popen(
                cmd,
                stdout=log_file,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
            status = result.wait()
        if status != 0:
            logger.error(f"Failed to run command: {result.communicate()}")
            return False
        return True

    def _node_telemetry_check(self, node: NodeDetails, lookback_hours: int = 24) -> str:
        message = f"{node.node_name}:"
        lookback = timedelta(hours=lookback_hours)

        diff = timedelta(seconds=datetime.now().timestamp() - node.last_heard)
        if diff >= lookback:
            offline_time = round(diff.total_seconds() / 3600, 1)
            message += f'\n ⚠️ Offline {offline_time} hours'
            return message
        else:
            message += '\n ✔️ Heard recently'

        volt = self.telemetry_check(
            node_id=node.node_id,
            telemetry_type=TelemetryType.VOLT,
            cutoff_value=3.5,
            operator_compare=operator.lt,
            lookback_time=lookback,
        )
        if volt != TelemetryCheckStatus.NOT_ENOUGH_DATA:
            message += (
                f"\n  Battery: {'❌' if volt == TelemetryCheckStatus.BAD else '✔️'}"
            )

        hum = self.telemetry_check(
            node_id=node.node_id,
            telemetry_type=TelemetryType.HUM,
            cutoff_value=50.0,
            operator_compare=operator.gt,
            lookback_time=lookback,
        )
        if hum != TelemetryCheckStatus.NOT_ENOUGH_DATA:
            message += (
                f"\n  Humidity: {'❌' if hum == TelemetryCheckStatus.BAD else '✔️'}"
            )

        return message

    def _cmd_waypoints(self, msg: list[str], user_id: str) -> UserResponse:
        """1 - !w: Get/Set waypoints

        Allows user to submit or request waypoints from the server

        Currently only supporting 1 waypoint at a time, but want to add `list[Coordinates]`

        `!w` return waypoints

        `!w latitude,longitude` adds a waypoint
        """
        if len(msg) > 2:
            return UserResponse(message="Invalid input", user_id=user_id)

        elif msg == ["!w"]:
            coords = self.db.get_waypoints()
            if len(coords) > 0:
                # TODO: handle multiple responses
                return UserResponse(
                    message=coords[0].to_message(),
                    user_id=user_id,
                )
            else:
                return UserResponse(message="No coordinates defined", user_id=user_id)

        try:
            c = msg[1].split(",")
            coords = Coordinates(latitude=float(c[0]), longitude=float(c[1]))
            logger.info(f"Received coordinates: {coords}")
            self.db.insert_waypoint(user_id, coords)
            return UserResponse(message="Waypoint accepted", user_id=user_id)

        except (ValueError, IndexError):
            logger.warning(f"Unable to conform message to coords: {msg}")
            return UserResponse(message="Invalid input", user_id=user_id)

    def _cmd_run_command(self, msg: list[str], user_id: str) -> UserResponse:
        """2 - !cmd: Run CLI commands

        Allows authenticated admin users to run pre-defined CLI commands
        """
        if not self.db.is_admin(node_id=user_id):
            logger.warning(f"Unauthorized user: {user_id}")
            return UserResponse(message="Unauthorized", user_id=user_id)
        elif self._commands == {}:
            return UserResponse(message="No commands defined", user_id=user_id)
        elif len(msg[1:]) == 0:
            return UserResponse(
                message=f"run {self._prefix}cmd list for a list of commands",
                user_id=user_id,
            )

        # rejoin the command and omit !cmd
        msg_joined = self._rejoin_msg(msg[1:])
        if msg_joined == "list":
            return UserResponse(
                message="\n".join(self._commands.keys()), user_id=user_id
            )

        cmd = self._commands.get(msg_joined)
        if cmd is None:
            return UserResponse(message="Command not found", user_id=user_id)

        cmd_success = self._run_subprocess(cmd.split(" "))
        if cmd_success:
            return UserResponse(
                message="Command executed successfully.", user_id=user_id
            )
        else:
            return UserResponse(
                message="Command failed. See logs for details.", user_id=user_id
            )

    def _cmd_monitor(self, msg: list[str], user_id: str) -> UserResponse:
        """3 - !m: Monitor node id

        Tell the handler to keep an eye out for updates or messages from specific nodes.

        Must be an admin to Read / Write updates.

        cmds:
        - `!m check` tell what nodes we're monitoring
        - `!m add {node_id}` add a node to monitor
        - `!m rm {node_id}` remove a monitoring node
        - `!m check` Iterates over monitoring nodes and generates health report
        """

        if not self.db.is_admin(node_id=user_id):
            logger.warning(f"Unauthorized user: {user_id}")
            return UserResponse(message="Unauthorized", user_id=user_id)

        elif len(msg) < 2 or msg[1] not in ["list", "add", "rm", "check"]:
            return UserResponse(
                message="Commands:\nadd, rm, list, check", user_id=user_id
            )

        elif msg[1] in ["list", "check"]:
            monitoring = self.db.get_monitoring_nodes()
            if len(monitoring) == 0:
                return UserResponse(
                    message="No monitoring nodes configured", user_id=user_id
                )
            elif msg[1] == "list":
                return UserResponse(
                    message="\n".join([n.node_name for n in monitoring]),
                    user_id=user_id,
                )
            return UserResponse(
                user_id=user_id,
                message="\n".join([self._node_telemetry_check(m) for m in monitoring]),
            )

        elif len(msg[2:]) == 0:
            return UserResponse(
                message=f"Must include one node ID with {msg[1]} command",
                user_id=user_id,
            )

        node_details = self.db.get_node_by_id(msg[2])
        if node_details is None:
            return UserResponse(
                message=f"Node not found in local DB: {msg[2]}", user_id=user_id
            )

        elif msg[1] == "add":
            self.db.set_monitoring_node(node_details.node_id, True)
            return UserResponse(
                message=f"Now monitoring: {node_details.node_name}",
                user_id=user_id,
            )

        elif msg[1] == "rm":
            self.db.set_monitoring_node(node_details.node_id, False)
            return UserResponse(
                message=f"No longer monitoring: {msg[2]}", user_id=user_id
            )

        return UserResponse(
            message=f"Command not recognized: {msg[1:]}", user_id=user_id
        )

    def _cmd_info(self, user_id: str) -> UserResponse:
        """98 - !i: Pkg info

        Returns service info such as version and URLs
        """
        resp = UserResponse(user_id=user_id, message=f"v{self._version}\n{self._url}")
        return resp

    def _cmd_help(self, user_id: str) -> UserResponse:
        """99 - !h: Help menu

        Returns a list of commands.

        All command functions should start with the command prefix of _cmd_ to be picked up.

        The first line should be formatted as such:

        `{cmd order} - !{cmd prefix}: {description}`
        """
        cmds: list[str] = []
        for name, member in inspect.getmembers(self.__class__, inspect.isfunction):
            # Check if it's a method and has a docstring
            if name.startswith("_cmd_"):
                doc = inspect.getdoc(member)
                if doc:
                    # strip the first line
                    first = doc.split("\n")[0]
                    cmds.append(first)

        # sort the commands by the leading number in the docstring
        # it might be easier to just do this by hand, but this is more fun
        cmds.sort()
        cmd_str = "\n".join(
            [c.split("- ")[-1].replace("!", self._prefix) for c in cmds]
        ).strip()
        return UserResponse(user_id=user_id, message=cmd_str)

    def telemetry_check(
        self,
        node_id: str,
        telemetry_type: TelemetryType,
        cutoff_value: float,
        operator_compare: Callable[[float, float], bool],
        lookback_time: timedelta,
    ) -> TelemetryCheckStatus:
        """Function that loads up node telemetry data within time range,
        averages it, and compares that value to a threshold.

        operator_compare must be an `operator` function such as
        `lt`, `gt`, `ge`, or `le`

        returns `True` if outside bounds, else `False`
        """

        tel = self.db.get_telemetry(
            node_id=node_id,
            telemetry_type=telemetry_type,
            cutoff_ts=datetime.now() - lookback_time,
        )
        if len(tel) == 0:
            logger.warning(f"No {telemetry_type} data for node {node_id}")
            return TelemetryCheckStatus.NOT_ENOUGH_DATA

        avg = mean(tel)
        if operator_compare(avg, cutoff_value):
            logger.warning(
                f"Telemetry type {telemetry_type} average {avg} is outside of cutoff value {cutoff_value}"
            )
            return TelemetryCheckStatus.BAD
        return TelemetryCheckStatus.GOOD

    def handle_telemetry(
        self, sender_id: str, telemetry_type: TelemetryType, telemetry_value
    ) -> bool:
        detail = self.db.get_node_by_id(sender_id)
        if detail is not None and detail.is_monitoring:
            logger.info(
                f"Received {telemetry_type} update from {detail.node_name}: {telemetry_value}"
            )
            self.db.insert_telemetry(detail.node_id, telemetry_type, telemetry_value)
            return True
        return False

    def handle_message(
        self,
        text: str,
        sender_id: str,
        message_id: str,
        hops: int | None = None,
        channel: str | None = None,
        listen_only: bool = False,
    ) -> UserResponse | None:
        """Core of the Message Handler

        If returns UserResponse, command accepted.
        If returns None, no action required
        """

        self.db.insert_rx_message(sender_id, message_id, text, hops, channel)

        resp = None
        if listen_only:
            return resp

        msg = self._prepare_message(text)
        if len(msg) == 0:
            return resp

        elif self._is_test(msg):
            resp = UserResponse(
                user_id=sender_id,
                message=f"Test message received: {self._rejoin_msg(msg)}",
            )
            if hops is not None:
                resp.message = f"Test message heard {hops} hops away"
            logger.info(f"Responding to test message from {sender_id}: {text}")

        elif msg[0].startswith(self._prefix):
            logger.info(f"Command received: {msg}")
            match msg[0]:
                case "!cmd":
                    resp = self._cmd_run_command(msg, sender_id)
                case "!w":
                    resp = self._cmd_waypoints(msg, sender_id)
                case "!m":
                    resp = self._cmd_monitor(msg, sender_id)
                case "!i":
                    resp = self._cmd_info(sender_id)
                case "!h":
                    resp = self._cmd_help(sender_id)
                case _:
                    logger.warning(f"Command not found: {msg[0]}")
                    resp = None

        if resp is not None:
            # log messages sent
            self.db.insert_tx_message(
                recipient_id=resp.user_id,
                reply_message_id=message_id,
                message=resp.message,
            )
        return resp
