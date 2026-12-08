"""V2 outbox worker: delivery, retry backoff and Telegram target resolution."""

import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from cuadra import config, db
from cuadra.agent import outbox, worker
from cuadra.ai import queue
from cuadra.channels import rate_limit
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
        rate_limit._buckets.clear()
        rate_limit._chat_last.clear()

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

    def test_rate_limited_message_stays_pending_without_spending_attempts(self):
        self._enqueue()

        async def send(_message):
            raise queue.RateLimited(
                3600, "telegram flood wait", account=True, penalize=True
            )

        result = asyncio.run(worker.deliver_next(self.conn, send=send))

        self.assertEqual(result["status"], "PENDING")
        self.assertEqual(result["attempts"], 0)
        self.assertEqual(result["rate_limit_hits"], 1)
        self.assertIsNotNone(result["next_attempt_at"])
        # Not due again until the cooldown expires.
        self.assertIsNone(asyncio.run(worker.deliver_next(self.conn, send=send)))

    def test_local_pacing_does_not_count_as_a_telegram_hit(self):
        self._enqueue()

        async def send(_message):
            raise queue.RateLimited(
                5, "token bucket", account=False, penalize=False
            )

        first = asyncio.run(worker.deliver_next(self.conn, send=send))
        second = asyncio.run(
            worker.deliver_next(self.conn, send=send, now="2999-01-01 00:00:00")
        )

        self.assertEqual(first["status"], "PENDING")
        self.assertEqual(second["status"], "PENDING")
        self.assertEqual(second["attempts"], 0)
        self.assertEqual(second["rate_limit_hits"], 0)

    def test_real_rate_limit_hits_eventually_fail_with_an_alert(self):
        self._enqueue()

        async def send(_message):
            raise queue.RateLimited(60, "peer flood", account=True, penalize=True)

        result = None
        with patch.object(config, "QUEUE_RATE_LIMIT_MAX_HITS", 2):
            for _ in range(2):
                result = asyncio.run(
                    worker.deliver_next(
                        self.conn, send=send, now="2999-01-01 00:00:00"
                    )
                )

        self.assertEqual(result["status"], "FAILED")
        self.assertEqual(result["rate_limit_hits"], 2)
        alert = self.conn.execute(
            "SELECT * FROM alerts WHERE kind = 'outbox_failed'"
        ).fetchone()
        self.assertIsNotNone(alert)
        self.assertEqual(alert["severity"], "critical")

    def test_closed_conversation_cancels_the_pending_message(self):
        self._enqueue()
        conversations.set_status(self.conn, self.conversation_id, "CLOSED")
        sent = []

        class FakeAdapter:
            async def send_text(self, target, text):
                sent.append((target, text))
                return "provider-closed"

        with patch(
            "cuadra.agent.worker.channels.get_adapter", return_value=FakeAdapter()
        ):
            result = asyncio.run(
                worker.deliver_next(
                    self.conn, send=worker.telegram_sender(self.conn)
                )
            )

        self.assertEqual(result["status"], "CANCELLED")
        self.assertEqual(sent, [])

    def test_token_bucket_defers_the_message_instead_of_failing_it(self):
        self._enqueue("worker-1")
        self._enqueue("worker-2")
        sent = []

        class FakeAdapter:
            async def send_text(self, target, text):
                sent.append(text)
                return "provider-bucket"

        with (
            patch.object(config, "USERBOT_TOKEN_BUCKET_CAPACITY", 1),
            patch.object(config, "USERBOT_TOKEN_BUCKET_REFILL_S", 3600),
            patch.object(config, "PER_CHAT_MIN_GAP_S", 0),
            patch(
                "cuadra.agent.worker.channels.get_adapter",
                return_value=FakeAdapter(),
            ),
        ):
            first = asyncio.run(
                worker.deliver_next(
                    self.conn, send=worker.telegram_sender(self.conn)
                )
            )
            second = asyncio.run(
                worker.deliver_next(
                    self.conn, send=worker.telegram_sender(self.conn)
                )
            )

        self.assertEqual(first["status"], "SENT")
        self.assertEqual(second["status"], "PENDING")
        self.assertEqual(second["attempts"], 0)
        self.assertEqual(len(sent), 1)

    def test_per_chat_floor_defers_the_second_message_to_the_same_chat(self):
        self._enqueue("worker-1")
        self._enqueue("worker-2")

        class FakeAdapter:
            async def send_text(self, target, text):
                return "provider-floor"

        with (
            patch.object(config, "USERBOT_TOKEN_BUCKET_CAPACITY", 10),
            patch.object(config, "USERBOT_TOKEN_BUCKET_REFILL_S", 0.001),
            patch.object(config, "PER_CHAT_MIN_GAP_S", 3600),
            patch(
                "cuadra.agent.worker.channels.get_adapter",
                return_value=FakeAdapter(),
            ),
        ):
            first = asyncio.run(
                worker.deliver_next(
                    self.conn, send=worker.telegram_sender(self.conn)
                )
            )
            second = asyncio.run(
                worker.deliver_next(
                    self.conn, send=worker.telegram_sender(self.conn)
                )
            )

        self.assertEqual(first["status"], "SENT")
        self.assertEqual(second["status"], "PENDING")
        self.assertEqual(second["attempts"], 0)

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
