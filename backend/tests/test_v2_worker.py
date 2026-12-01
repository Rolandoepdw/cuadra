"""V2 outbox worker: delivery, retry backoff and Telegram target resolution."""

import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from cuadra import config, db
from cuadra.agent import outbox, worker
from cuadra.domain import conversations


class V2WorkerTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._old_db = config.DB_PATH
        config.DB_PATH = Path(self._tmp.name) / "test.db"
        self.conn = db.connect()
        db.apply_migrations(self.conn)
        customer = conversations.get_or_create_customer(
            self.conn, "telegram", "worker-user", "Cliente Worker"
        )
        conversation = conversations.get_or_create_open_conversation(
            self.conn, int(customer["id"]), "telegram", identity="userbot"
        )
        self.conversation_id = int(conversation["id"])

    def tearDown(self):
        self.conn.close()
        config.DB_PATH = self._old_db
        self._tmp.cleanup()

    def _enqueue(self, key: str = "worker-1"):
        return outbox.enqueue(
            self.conn,
            conversation_id=self.conversation_id,
            channel="telegram",
            account_id="cuadra",
            thread_id="thread-1",
            kind="text",
            payload={"text": "hola"},
            idempotency_key=key,
        )

    def test_success_marks_the_message_as_sent(self):
        row = self._enqueue()

        async def send(_message):
            return "provider-1"

        result = asyncio.run(worker.deliver_next(self.conn, send=send))
        self.assertEqual(result["status"], "SENT")
        self.assertEqual(result["provider_message_id"], "provider-1")
        self.assertEqual(outbox.get_message(self.conn, row["id"])["status"], "SENT")

    def test_failure_schedules_a_retry_and_does_not_redeliver_immediately(self):
        self._enqueue()

        async def send(_message):
            raise RuntimeError("timeout")

        result = asyncio.run(worker.deliver_next(self.conn, send=send))
        self.assertEqual(result["status"], "PENDING")
        self.assertEqual(result["attempts"], 1)
        self.assertIsNotNone(result["next_attempt_at"])
        self.assertIsNone(asyncio.run(worker.deliver_next(self.conn, send=send)))

    def test_max_attempts_marks_the_message_failed(self):
        self._enqueue()

        async def send(_message):
            raise RuntimeError("timeout")

        future = "2999-01-01 00:00:00"
        for _ in range(3):
            result = asyncio.run(
                worker.deliver_next(self.conn, send=send, now=future)
            )
        self.assertEqual(result["status"], "FAILED")
        self.assertEqual(result["attempts"], 3)

    def test_deliver_due_drains_the_queue_and_stops(self):
        self._enqueue("worker-1")
        self._enqueue("worker-2")

        async def send(_message):
            return None

        results = asyncio.run(
            worker.deliver_due(self.conn, send=send, limit=10)
        )
        self.assertEqual(len(results), 2)
        self.assertEqual({row["status"] for row in results}, {"SENT"})
        self.assertEqual(
            asyncio.run(worker.deliver_due(self.conn, send=send)), []
        )

    def test_telegram_sender_resolves_the_stored_target(self):
        self._enqueue()
        message = outbox.list_outbox(self.conn)[0]
        sent = {}

        class FakeAdapter:
            async def send_text(self, target, text):
                sent["target"] = target
                sent["text"] = text
                return "provider-2"

        with patch(
            "cuadra.agent.worker.channels.get_adapter", return_value=FakeAdapter()
        ):
            provider_id = asyncio.run(worker.telegram_sender(self.conn)(message))
        self.assertEqual(provider_id, "provider-2")
        self.assertEqual(sent["target"], "worker-user")
        self.assertEqual(sent["text"], "hola")

    def test_telegram_sender_rejects_non_text(self):
        message = {
            "kind": "image",
            "conversation_id": self.conversation_id,
            "channel": "telegram",
            "payload": {},
        }
        with self.assertRaisesRegex(ValueError, "unsupported outbox kind"):
            asyncio.run(worker.telegram_sender(self.conn)(message))
