import asyncio
import logging
from os import environ
from sys import exit

from meshcore import EventType, MeshCore
from meshcore.events import Event

from meshcommandhandler import MeshCommandHandler
from meshcommandhandler.models import NodeDetails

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
    def contact_adapter(contacts: list[dict]) -> list[NodeDetails]:
        nodes = []
        for contact in contacts:
            n = NodeDetails(
                node_id=contact["public_key"],
                node_name=contact.get("adv_name"),
                raw_data=contact,
                last_heard=contact["last_advert"],
            )
            nodes.append(n)
        return nodes

    async def handle_messages(event: Event) -> None:
        data = event.payload
        sender = data.get("pubkey_prefix")
        ts = data.get("sender_timestamp")
        dest = mc.get_contact_by_key_prefix(sender)
        hops = data.get("path_len")

        message_type = data.get("type")
        channel = "PRIVATE" if message_type == "PRIV" else data.get("channel_idx")

        if dest:
            response = handler.handle_message(
                text=data.get("text"),
                sender_id=dest.get("public_key"),
                message_id=ts,
                hops=hops if hops != 255 else 0,
                channel=channel,
                listen_only=channel != "PRIVATE",
            )
            if response is not None:
                sent = await mc.commands.send_msg(dest, response.message)
                if sent.type == EventType.ERROR:
                    logger.error(f'Unable to send message: {sent.payload}')
                    # TODO: add ability to queue alert messages to admins

    async def handle_advert(event: Event) -> None:
        advert_key = event.payload.get("public_key")
        node_details = mc.get_contact_by_key_prefix(advert_key)
        if node_details:
            logger.info(
                f"Received advertisement from node {node_details.get('adv_name')}"
            )
            handler.db.insert_nodes(contact_adapter([node_details]))

    mc = await MeshCore.create_tcp(NODE_IP, NODE_PORT)
    mc.auto_update_contacts = True

    await mc.start_auto_message_fetching()
    await mc.ensure_contacts()
    handler.db.insert_nodes(contact_adapter(mc.contacts.values()))

    for node in ADMIN_NODES:
        dest = mc.get_contact_by_key_prefix(node)
        if dest:
            handler.db.insert_admin_node(
                node_id=dest.get("public_key"), node_name=dest.get("adv_name")
            )

    private_subscription = mc.subscribe(EventType.CONTACT_MSG_RECV, handle_messages)
    public_subscription = mc.subscribe(EventType.CHANNEL_MSG_RECV, handle_messages)
    advert_subscription = mc.subscribe(EventType.ADVERTISEMENT, handle_advert)

    try:
        while mc.is_connected:
            await asyncio.sleep(1)
        logger.info('Radio disconnected. Exiting.')
    except KeyboardInterrupt:
        pass
    except Exception:
        logger.exception("Encountered critical error")
    finally:
        handler.db.close()
        mc.stop()
        mc.unsubscribe(private_subscription)
        mc.unsubscribe(public_subscription)
        mc.unsubscribe(advert_subscription)
        await mc.stop_auto_message_fetching()
        await mc.disconnect()
        exit(0)


if __name__ == "__main__":
    asyncio.run(main())
