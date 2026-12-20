import asyncio
import logging
from os import environ
from sys import exit

from meshcore import MeshCore, EventType
from meshcore.events import Event

from meshcommandhandler import MeshCommandHandler


NODE_IP = environ.get("NODE_IP", "0.0.0.0")
NODE_PORT = int(environ.get("NODE_PORT", "5050"))
ADMIN_NODES = environ.get("ADMIN_NODES", "").split()
DB_PATH = environ.get("DB_PATH", ":memory:")
COMMANDS_JSON = environ.get("COMMANDS_JSON")


logging.basicConfig(
    level=logging.INFO, format="{asctime} - {levelname} - {name}: {message}", style="{"
)
logger = logging.getLogger(__name__)

handler = MeshCommandHandler(commands_json=COMMANDS_JSON, db_path=DB_PATH)


async def main():
    async def private_message(event: Event) -> None:
        data = event.payload
        sender = data.get("pubkey_prefix")
        ts = data.get("sender_timestamp")
        dest = mc.get_contact_by_key_prefix(sender)
        hops = data.get("path_len")
        if dest:
            response = handler.handle_message(
                text=data.get("text"),
                sender_id=dest.get("public_key"),
                message_id=ts,
                hops=hops if hops != 255 else 0,
            )
            if response is not None:
                await mc.commands.send_msg(dest, response.message)

    mc = await MeshCore.create_tcp(NODE_IP, NODE_PORT)
    await mc.start_auto_message_fetching()
    await mc.ensure_contacts()
    for node in ADMIN_NODES:
        dest = mc.get_contact_by_key_prefix(node)
        if dest:
            handler.db.insert_admin_node(
                node_id=dest.get("public_key"), node_name=dest.get("adv_name")
            )

    private_subscription = mc.subscribe(EventType.CONTACT_MSG_RECV, private_message)

    try:
        while mc.is_connected:
            await asyncio.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        mc.stop()
        mc.unsubscribe(private_subscription)
        await mc.stop_auto_message_fetching()
        await mc.disconnect()
        print("exiting")
        exit(0)


if __name__ == "__main__":
    asyncio.run(main())
