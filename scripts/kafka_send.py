"""Dev tool: publish one customer message in the platform's exact format to `turn.inbound`,
then print the `turn.outbound` records for that user seen within N seconds.

    uv run python scripts/kafka_send.py --channel WHATSAPP --mobile 5550100001 --text "hello"
    uv run python scripts/kafka_send.py --channel WHATSAPP --mobile 5550100001 --reply-id ID

The user id is derived from the channel and mobile, so repeated runs talk to the same
conversation. Bootstrap servers and topics come from `RE_KAFKA__*` (defaults: localhost:9092).
"""

import argparse
import asyncio
import json
import sys
from datetime import UTC, datetime
from time import monotonic
from uuid import NAMESPACE_URL, uuid4, uuid5

from engine.channels.kafka.aiokafka_broker import create_consumer, create_producer
from engine.settings import KafkaSettings


def _body(args: argparse.Namespace, message_id: str) -> dict[str, object]:
    now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    content: dict[str, object] = (
        {"type": "INTERACTIVE", "reply": {"id": args.reply_id, "title": args.reply_title}}
        if args.reply_id
        else {"type": "TEXT", "text": args.text}
    )
    return {
        "messageId": message_id,
        "userId": args.user_id or str(uuid5(NAMESPACE_URL, f"{args.channel}:{args.mobile}")),
        "channel": args.channel,
        "address": args.mobile if args.channel != "WEB" else f"web-{args.mobile}",
        "content": content,
        "externalMessageId": f"ext-{message_id[:8]}",
        "callId": None,
        "language": None,
        "sentAt": now,
        "receivedAt": now,
        "sessionId": args.session_id or str(uuid5(NAMESPACE_URL, f"session:{args.mobile}")),
        "mobileNumber": None if args.channel == "WEB" else args.mobile,
    }


async def main(args: argparse.Namespace) -> int:
    settings = KafkaSettings(bootstrap_servers=args.bootstrap)
    message_id = str(uuid4())
    body = _body(args, message_id)
    user_id = str(body["userId"])
    consumer = create_consumer(
        settings, topic=settings.outbound_topic, group_id=None, offset_reset="latest"
    )
    await consumer.start()
    await consumer.next_record(1.0)  # joins the partitions before we publish
    producer = create_producer(settings)
    correlation_id = str(uuid4())
    await producer.send(
        settings.inbound_topic,
        key=user_id,
        value=json.dumps(body).encode(),
        headers={
            "eventId": str(uuid4()).encode(),
            "eventType": b"message.inbound",
            "correlationId": correlation_id.encode(),
        },
    )
    await producer.stop()
    print(f"sent message.inbound messageId={message_id} correlationId={correlation_id}")
    deadline = monotonic() + args.wait
    seen = 0
    while (left := deadline - monotonic()) > 0:
        record = await consumer.next_record(min(left, 1.0))
        if record is None or record.key != user_id:
            continue
        seen += 1
        headers = {name: value.decode() for name, value in record.headers.items()}
        print(f"--- outbound #{seen} headers={headers}")
        print(json.dumps(json.loads(record.value or b"{}"), indent=2))
    await consumer.stop()
    print(f"{seen} outbound record(s) within {args.wait}s")
    return 0 if seen else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--channel", default="WHATSAPP", choices=["WHATSAPP", "VOICE", "WEB"])
    parser.add_argument("--mobile", default="5550100001")
    parser.add_argument("--text", default="My GPU instance is not responding")
    parser.add_argument("--reply-id", default=None, help="tapped option id (content.reply.id)")
    parser.add_argument("--reply-title", default=None)
    parser.add_argument("--user-id", default=None)
    parser.add_argument("--session-id", default=None)
    parser.add_argument("--bootstrap", default="localhost:9092")
    parser.add_argument("--wait", type=float, default=60.0)
    sys.exit(asyncio.run(main(parser.parse_args())))
