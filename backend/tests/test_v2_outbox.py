"""V2 outbox: idempotent enqueue, claim, send and retry."""

import tempfile
import unittest
from pathlib import Path

from cuadra import config, db
from cuadra.agent import outbox
from cuadra.domain import conversations
from cuadra.domain.errors import Invalid


class V2OutboxTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._old_db = config.DB_PATH
        config.DB_PATH = Path(self._tmp.name) / "test.db"
        self.conn = db.connect()
        db.apply_migrations(self.conn)
        customer = conversations.get_or_create_customer(
            self.conn, "telegram", "v2-outbox-user", "Cliente Outbox"
        )
        conversation = conversations.get_or_create_open_conversation(
            self.conn, customer["id"], "telegram", identity="userbot"
        )
        self.conversation_id = int(conversation["id"])

    def tearDown(self):
        self.conn.close()
        config.DB_PATH = self._old_db
        self._tmp.cleanup()

    def _enqueue(self, key: str = "out-1"):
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

    def test_enqueue_is_idempotent(self):
        first = self._enqueue()
        second = self._enqueue()
        self.assertEqual(first["id"], second["id"])
        self.assertEqual(first["payload"], {"text": "hola"})
        self.assertEqual(len(outbox.list_outbox(self.conn)), 1)

    def test_claim_moves_one_row_to_sending(self):
        first = self._enqueue("out-1")
        claimed = outbox.claim_next(self.conn)
        self.assertEqual(claimed["id"], first["id"])
        self.assertEqual(claimed["status"], "SENDING")
        self.assertIsNone(outbox.claim_next(self.conn))

    def test_mark_sent_records_provider_id(self):
        self._enqueue()
        claimed = outbox.claim_next(self.conn)
        sent = outbox.mark_sent(self.conn, claimed["id"], "provider-123")
        self.assertEqual(sent["status"], "SENT")
        self.assertEqual(sent["provider_message_id"], "provider-123")
        self.assertIsNotNone(sent["sent_at"])

    def test_failure_retries_then_marks_failed(self):
        self._enqueue()
        first = outbox.claim_next(self.conn)
        retry = outbox.mark_failed(self.conn, first["id"], "timeout")
        self.assertEqual(retry["status"], "PENDING")
        self.assertEqual(retry["attempts"], 1)

        second = outbox.claim_next(self.conn)
        retry = outbox.mark_failed(self.conn, second["id"], "timeout")
        self.assertEqual(retry["status"], "PENDING")
        self.assertEqual(retry["attempts"], 2)

        third = outbox.claim_next(self.conn)
        failed = outbox.mark_failed(self.conn, third["id"], "timeout")
        self.assertEqual(failed["status"], "FAILED")
        self.assertEqual(failed["attempts"], 3)

    def test_future_retry_is_not_claimed_until_due(self):
        self._enqueue()
        claimed = outbox.claim_next(self.conn)
        retry = outbox.mark_failed(
            self.conn, claimed["id"], "rate limit", next_attempt_at="2999-01-01 00:00:00"
        )
        self.assertEqual(retry["status"], "PENDING")
        self.assertIsNone(outbox.claim_next(self.conn))

    def test_stale_sending_row_is_recovered(self):
        row = self._enqueue()
        self.conn.execute(
            "UPDATE outbox SET status = 'SENDING', updated_at = datetime('now', '-1 hour') "
            "WHERE id = ?",
            (row["id"],),
        )
        self.conn.commit()
        recovered = outbox.claim_next(self.conn, stale_after_s=300)
        self.assertEqual(recovered["id"], row["id"])
        self.assertEqual(recovered["status"], "SENDING")

    def test_mark_sent_rejects_a_row_that_was_not_claimed(self):
        row = self._enqueue()
        with self.assertRaises(Invalid):
            outbox.mark_sent(self.conn, row["id"], "provider-123")
