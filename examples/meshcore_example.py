import asyncio
import logging
from os import environ
from sys import exit

from meshcore import EventType, MeshCore
from meshcore.events import Event

from meshcommandhandler import MeshCommandHandler
from meshcommandhandler.models import ChannelDetails, NodeDetails, TelemetryType

NODE_IP = environ.get("NODE_IP", "0.0.0.0")
NODE_PORT = int(environ.get("NODE_PORT", "5050"))
ADMIN_NODES = environ.get("ADMIN_NODES", "").split()
DB_PATH = environ.get("DB_PATH", ":memory:")
COMMANDS_JSON = environ.get("COMMANDS_JSON")
TELEMETRY_PULL_HOURS = int(environ.get("TELEMETRY_PULL_HOURS", "10"))


logging.basicConfig(
    level=logging.INFO, format="{asctime} - {levelname} - {name}: {message}", style="{"
)
logger = logging.getLogger(__name__)

handler = MeshCommandHandler(commands_json=COMMANDS_JSON, db_path=DB_PATH)


async def main():
    def contact_adapter(contacts: list[dict]) -> list[NodeDetails]:
        nodes = []
        for contact in contacts:
            print(contact)
            n = NodeDetails(
                node_id=contact["public_key"],
                node_name=contact.get("adv_name"),
                raw_data=contact,
                last_heard=contact["lastmod"],
            )
            nodes.append(n)
        return nodes

    async def load_channels() -> None:
        channels = []
        for i in range(20):
            c = await mc.commands.get_channel(i)
            if c.payload["channel_name"] != "":
                details = ChannelDetails(
                    id=str(c.payload["channel_idx"]),
                    name=c.payload["channel_name"],
                    secret=str(c.payload["channel_secret"]),
                )
                channels.append(details)
        handler.db.insert_channels(channels)

    async def monitor_nodes() -> None:
        monitor = handler.db.get_monitoring_nodes()
        for n in monitor:
            # get list of nodes to request telemetry from
            logger.info(f"Requesting telemetry from: {n.node_name}")
            await mc.commands.req_telemetry_sync(n.node_id)

    async def handle_telemetry(event: Event) -> None:
        payload = event.payload
        sender = payload.get("pubkey_prefix")
        for value in payload.get("lpp", []):
            try:
                handler.handle_telemetry(
                    sender_id=sender,
                    telemetry_type=TelemetryType(value.get("type")),
                    telemetry_value=value.get("value"),
                )
            except ValueError:
                logger.info(f"Ignoring telemetry type: {value.get('type')}")
        node_details = mc.get_contact_by_key_prefix(sender)
        if node_details:
            handler.db.insert_nodes(contact_adapter([node_details]))

    async def handle_messages(event: Event) -> None:
        try:
            data = event.payload
            text = data["text"]
            ts = data["sender_timestamp"]
            hops = data["path_len"]

            if data["type"] == "PRIV":
                dest = mc.get_contact_by_key_prefix(data["pubkey_prefix"])
                channel = "PRIVATE"
            else:
                # meshcore public messages always look like: `node_name: text`
                dest = mc.get_contact_by_name(text.split(":")[0])
                channel = data["channel_idx"]

            if dest:
                response = handler.handle_message(
                    text=text,
                    sender_id=dest.get("public_key"),
                    message_id=ts,
                    hops=hops if hops != 255 else 0,
                    channel=channel,
                    listen_only=channel != "PRIVATE",
                )
                if response is not None:
                    sent = await mc.commands.send_msg(
                        response.user_id, response.message
                    )
                    if sent.type == EventType.ERROR:
                        logger.error(f"Unable to send message: {sent.payload}")
                        # TODO: add ability to queue alert messages to admins
        except KeyError:
            logger.exception("Unable to extract key from message payload")

    async def handle_advert(event: Event) -> None:
        advert_key = event.payload.get("public_key")
        node_details = mc.get_contact_by_key_prefix(advert_key)
        if node_details:
            handler.db.insert_nodes(contact_adapter([node_details]))

    mc = await MeshCore.create_tcp(NODE_IP, NODE_PORT)
    logger.info(f"Connected to radio: {NODE_IP}")
    mc.auto_update_contacts = True

    await mc.start_auto_message_fetching()
    await mc.ensure_contacts()
    await load_channels()
    handler.db.insert_nodes(contact_adapter(mc.contacts.values()))

    for node in ADMIN_NODES:
        if not handler.db.set_admin_node(node):
            logger.error(f"Unable to set admin node: {node}")

    private_subscription = mc.subscribe(EventType.CONTACT_MSG_RECV, handle_messages)
    public_subscription = mc.subscribe(EventType.CHANNEL_MSG_RECV, handle_messages)
    advert_subscription = mc.subscribe(EventType.ADVERTISEMENT, handle_advert)
    telemetry_subscription = mc.subscribe(
        EventType.TELEMETRY_RESPONSE, handle_telemetry
    )

    try:
        while mc.is_connected:
            await monitor_nodes()
            await asyncio.sleep(3600 * TELEMETRY_PULL_HOURS)
        logger.info("Radio disconnected. Exiting.")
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
        mc.unsubscribe(telemetry_subscription)
        await mc.stop_auto_message_fetching()
        await mc.disconnect()
        exit(0)


if __name__ == "__main__":
    asyncio.run(main())
