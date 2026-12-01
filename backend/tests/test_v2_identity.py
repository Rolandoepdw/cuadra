"""V2 CI identity: candidates, audited merge and no silent auto-merge."""

import tempfile
import unittest
from pathlib import Path

from cuadra import config, db
from cuadra.domain import customer_identity, deals


class V2IdentityTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._old_db = config.DB_PATH
        config.DB_PATH = Path(self._tmp.name) / "test.db"
        self.conn = db.connect()
        db.apply_migrations(self.conn)
        self.conn.execute(
            "INSERT INTO customers (id, name, preferences_json) VALUES "
            "(1, 'Cliente Telegram', '{}'), (2, 'Cliente WhatsApp', '{}')"
        )
        self.conn.execute(
            """INSERT INTO conversations (id, customer_id, channel, status)
               VALUES (1, 1, 'telegram', 'ACTIVE'), (2, 2, 'whatsapp', 'ACTIVE')"""
        )
        self.conn.execute(
            """INSERT INTO channel_threads
               (channel, account_id, thread_id, customer_id, conversation_id)
               VALUES ('whatsapp', 'bot', 'thread-2', 2, 2)"""
        )
        self.conn.commit()

    def tearDown(self):
        self.conn.close()
        config.DB_PATH = self._old_db
        self._tmp.cleanup()

    def _deal(self):
        return deals.create_deal(
            self.conn,
            customer_id=2,
            product_id=None,
            quantity=1,
            channel_focus="whatsapp",
        )

    def test_normalize_ci(self):
        self.assertEqual(customer_identity.normalize_ci("850-101 12345"), "85010112345")
        self.assertIsNone(customer_identity.normalize_ci(""))
        self.assertIsNone(customer_identity.normalize_ci("abc"))

    def test_same_ci_creates_one_candidate_without_auto_merge(self):
        first = customer_identity.record_ci(
            self.conn, 1, "85010112345", verified=True, source="operator"
        )
        self.assertEqual(first["candidate_ids"], [])
        second = customer_identity.record_ci(
            self.conn, 2, "850-101-12345", verified=True, source="operator"
        )
        self.assertEqual(len(second["candidate_ids"]), 1)
        self.assertEqual(
            self.conn.execute(
                "SELECT status FROM customer_merge_candidates WHERE id = ?",
                (second["candidate_ids"][0],),
            ).fetchone()["status"],
            "OPEN",
        )
        # Two customers remain until an explicit merge.
        statuses = {
            row["id"]: row["status"]
            for row in self.conn.execute("SELECT id, status FROM customers")
        }
        self.assertEqual(statuses, {1: "ACTIVE", 2: "ACTIVE"})

        repeated = customer_identity.record_ci(
            self.conn, 2, "85010112345", verified=True, source="operator"
        )
        self.assertEqual(repeated["candidate_ids"], second["candidate_ids"])
        self.assertEqual(
            self.conn.execute(
                "SELECT COUNT(*) FROM customer_merge_candidates"
            ).fetchone()[0],
            1,
        )

    def test_approve_candidate_merges_ci_deal_and_channel_thread(self):
        deal = self._deal()
        customer_identity.record_ci(self.conn, 1, "85010112345", verified=True)
        result = customer_identity.record_ci(self.conn, 2, "85010112345", verified=True)
        candidate_id = result["candidate_ids"][0]

        merged = customer_identity.approve_candidate(
            self.conn, candidate_id, reason="Mismo CI verificado"
        )

        self.assertEqual(merged["status"], "MERGED")
        self.assertEqual(
            self.conn.execute("SELECT status FROM customers WHERE id = 2").fetchone()[0],
            "MERGED",
        )
        self.assertEqual(
            self.conn.execute("SELECT customer_id FROM deals WHERE id = ?", (deal["id"],)).fetchone()[0],
            1,
        )
        self.assertEqual(
            self.conn.execute(
                "SELECT customer_id FROM channel_threads WHERE thread_id = 'thread-2'"
            ).fetchone()[0],
            1,
        )
        self.assertEqual(
            self.conn.execute(
                "SELECT customer_id FROM customer_ci WHERE normalized = '85010112345'"
            ).fetchall()[0][0],
            1,
        )

    def test_reject_candidate_preserves_both_customers(self):
        customer_identity.record_ci(self.conn, 1, "85010112345", verified=True)
        result = customer_identity.record_ci(self.conn, 2, "85010112345", verified=True)
        candidate = customer_identity.reject_candidate(
            self.conn, result["candidate_ids"][0], reason="No es la misma persona"
        )
        self.assertEqual(candidate["status"], "REJECTED")
        self.assertEqual(
            {
                row["id"]: row["status"]
                for row in self.conn.execute("SELECT id, status FROM customers")
            },
            {1: "ACTIVE", 2: "ACTIVE"},
        )
