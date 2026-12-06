import inspect
import logging
import subprocess
from datetime import datetime
from json import load
from os import path

from meshcommandhandler import __version__

from .models import Coordinates, TelemetryType, UserResponse

logger = logging.getLogger(__name__)


class MeshCommandHandler:
    def __init__(
        self,
        command_prefix: str = "!",
        admins: set | None = None,
        monitoring_nodes: set | None = None,
        commands_json: str | None = None,
    ) -> None:

        self._prefix = command_prefix
        self._admins = admins if admins is not None else set()
        self._monitoring = (
            monitoring_nodes if monitoring_nodes is not None else set()
        )
        # TODO: replace telemetry_data with DB that can handle multiple nodes
        self._telemetry_data: dict[TelemetryType, list] = {}
        self._telemetry_limit: int = 20
        self._version = __version__
        self._url = "https://github.com/migillett/MeshCommandHandler"
        logger.info(f"Message Handler v{self._version} Initialized")

        self._coordinates: Coordinates | None = None
        self._commands: dict = {}
        self._load_commands(json_path=commands_json)

    def _load_commands(self, json_path: str | None = None) -> None:
        if json_path is not None and path.exists(json_path):
            with open(path.join(json_path), "r") as json_file:
                self._commands = load(json_file)
                logger.info(f"Loaded commands: {self._commands}")
        else:
            logger.info("Unable to load commands JSON file")

    def _is_authorized(self, user_id: str) -> bool:
        return user_id in self._admins

    def _prepare_message(self, message: str) -> list[str]:
        msg = message.strip()
        return [w.lower() for w in msg.split()]

    def _rejoin_msg(self, message_list: list[str]) -> str:
        return " ".join(message_list).strip()

    def _is_test(self, msg: list[str]) -> bool:
        return len(msg) == 1 and msg[0] in ["test", "testing", "ping"]

    def _prune_telemetry(self, telemetry_type: TelemetryType) -> None:
        tel = self._telemetry_data[telemetry_type]
        if len(tel) > self._telemetry_limit:
            self._telemetry_data[telemetry_type] = tel[-self._telemetry_limit:]

    def _run_subprocess(self, cmd: list[str]) -> None:
        logger.info(f"Executing cmd: {cmd}")
        with open(f"./{datetime.now().timestamp()}_cmd.log", "w") as log_file:
            subprocess.Popen(
                cmd,
                stdout=log_file,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )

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
            if self._coordinates is not None:
                return UserResponse(
                    message=self._coordinates.to_message(),
                    user_id=user_id,
                )
            else:
                return UserResponse(message="No coordinates defined", user_id=user_id)

        try:
            c = msg[1].split(",")
            self._coordinates = Coordinates(latitude=c[0], longitude=c[1])
            logger.info(f"Received coordinates: {self._coordinates}")
            return UserResponse(message="Waypoint accepted", user_id=user_id)

        except (ValueError, IndexError):
            logger.warning(f"Unable to conform message to coords: {msg}")
            return UserResponse(message="Invalid input", user_id=user_id)

    def _cmd_run_command(self, msg: list[str], user_id: str) -> UserResponse:
        """2 - !cmd: Run CLI commands

        Allows authenticated admin users to run pre-defined CLI commands
        """
        if not self._is_authorized(user_id=user_id):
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
                message=",".join(self._commands.keys()), user_id=user_id
            )

        cmd = self._commands.get(msg_joined)
        if cmd is None:
            return UserResponse(message="Command not found", user_id=user_id)
        else:
            self._run_subprocess(cmd.split(" "))
            return UserResponse(message="Command executing...", user_id=user_id)

    def _cmd_monitor(self, msg: list[str], user_id: str) -> UserResponse:
        """3 - !m: Monitor node id

        Tell the handler to keep an eye out for updates or messages from specific nodes.

        Must be an admin to Read / Write updates.

        cmds:
        - `!m list` tell what nodes we're monitoring
        - `!m add {node_id}` add a node to monitor
        - `!m rm {node_id}` remove a monitoring node
        """
        if not self._is_authorized(user_id=user_id):
            logger.warning(f"Unauthorized user: {user_id}")
            return UserResponse(message="Unauthorized", user_id=user_id)

        elif len(msg) < 2:
            return UserResponse(
                message="Available commands:\n add\n rm\n list", user_id=user_id
            )

        elif msg[1] == "list":
            if len(self._monitoring) == 0:
                return UserResponse(
                    message="No monitoring nodes configured", user_id=user_id
                )
            return UserResponse(message="\n".join(self._monitoring), user_id=user_id)

        elif len(msg[2:]) == 0:
            return UserResponse(
                message="Must include node ID with command", user_id=user_id
            )

        elif msg[1] == "add":
            self._monitoring.update(msg[2:])
            return UserResponse(
                message=f"Now monitoring: {'\n'.join(self._monitoring)}",
                user_id=user_id,
            )

        elif msg[1] == "rm":
            try:
                self._monitoring.remove(msg[2])
                return UserResponse(
                    message=f"No longer monitoring: {msg[2]}", user_id=user_id
                )
            except KeyError:
                return UserResponse(
                    message=f"Node not found: {msg[2]}", user_id=user_id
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

    def handle_telemetry(
        self, sender_id: str, telemetry_type: TelemetryType, telemetry_value: any
    ) -> bool:
        if sender_id in self._monitoring:
            logger.info(
                f"Received {telemetry_type} update from {sender_id}: {telemetry_value}"
            )
            if telemetry_type not in self._telemetry_data:
                self._telemetry_data[telemetry_type] = []
            self._telemetry_data[telemetry_type].append(telemetry_value)

            # auto-prune at n values
            self._prune_telemetry(telemetry_type)

            return True
        return False

    def handle_message(
        self, text: str, sender_id: str, hops: int | None = None
    ) -> UserResponse | None:
        """Core of the Message Handler

        If returns UserResponse, command accepted.
        If returns None, no action required
        """

        msg = self._prepare_message(text)
        if len(msg) == 0:
            return None

        elif self._is_test(msg):
            msg = f"Test message received: {self._rejoin_msg(msg)}"
            if hops is not None:
                msg = f"Test message heard {hops} hops away"
            return UserResponse(user_id=sender_id, message=msg)

        elif not msg[0].startswith(self._prefix):
            # from here on out, ignore all messages without prefix
            return None

        logger.info(f"Command received: {msg}")
        match msg[0]:
            case "!cmd":
                return self._cmd_run_command(msg, sender_id)
            case "!w":
                return self._cmd_waypoints(msg, sender_id)
            case "!m":
                return self._cmd_monitor(msg, sender_id)
            case "!i":
                return self._cmd_info(sender_id)
            case "!h":
                return self._cmd_help(sender_id)
            case _:
                logger.warning(f"Command not found: {msg[0]}")
                return None
