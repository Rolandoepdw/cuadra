"""V2 foundation schema: ledger, deals, decisions, outbox and identity."""

import sqlite3
import tempfile
import unittest
from pathlib import Path

from cuadra import config, db
from cuadra.domain import conversations


class V2SchemaTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._old_db = config.DB_PATH
        config.DB_PATH = Path(self._tmp.name) / "test.db"
        self.conn = db.connect()
        try:
            db.apply_migrations(self.conn)
        except Exception:
            self.conn.close()
            raise

    def tearDown(self):
        self.conn.close()
        config.DB_PATH = self._old_db
        self._tmp.cleanup()

    def _tables(self) -> set[str]:
        return {
            row[0]
            for row in self.conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }

    def _conversation(self) -> int:
        customer = conversations.get_or_create_customer(
            self.conn, "telegram", "v2-schema-user", "Cliente V2"
        )
        conversation = conversations.get_or_create_open_conversation(
            self.conn,
            customer["id"],
            "telegram",
            identity="userbot",
        )
        return int(conversation["id"])

    def test_v2_core_tables_exist(self):
        expected = {
            "conversation_events",
            "conversation_state",
            "deals",
            "turn_decisions",
            "llm_attempts",
            "llm_usage",
            "alerts",
            "channel_threads",
            "outbox",
            "feature_flags",
            "customer_ci",
            "customer_merge_candidates",
        }
        self.assertTrue(expected <= self._tables(), expected - self._tables())

    def test_conversation_state_has_one_projection_per_conversation(self):
        conversation_id = self._conversation()
        self.conn.execute(
            """INSERT INTO conversation_state
               (conversation_id, mode, stage, state_version)
               VALUES (?, 'DISCOVERY', 'OPEN', 1)""",
            (conversation_id,),
        )
        with self.assertRaises(sqlite3.IntegrityError):
            self.conn.execute(
                """INSERT INTO conversation_state
                   (conversation_id, mode, stage, state_version)
                   VALUES (?, 'CLOSING', 'OPEN', 2)""",
                (conversation_id,),
            )

    def test_outbox_idempotency_key_is_unique(self):
        conversation_id = self._conversation()
        row = (
            conversation_id,
            "telegram",
            "cuadra",
            "v2-schema-user",
            "text",
            '{"text":"hola"}',
            "same-key",
        )
        sql = """INSERT INTO outbox
                 (conversation_id, channel, account_id, thread_id, kind,
                  payload_json, idempotency_key)
                 VALUES (?, ?, ?, ?, ?, ?, ?)"""
        self.conn.execute(sql, row)
        with self.assertRaises(sqlite3.IntegrityError):
            self.conn.execute(sql, row)

    def test_customer_ci_is_unique_per_customer_not_global(self):
        first = conversations.get_or_create_customer(
            self.conn, "telegram", "v2-ci-one", "Cliente Uno"
        )
        second = conversations.get_or_create_customer(
            self.conn, "telegram", "v2-ci-two", "Cliente Dos"
        )
        sql = """INSERT INTO customer_ci
                 (customer_id, value, normalized, verified)
                 VALUES (?, ?, ?, 1)"""
        self.conn.execute(sql, (first["id"], "85010112345", "85010112345"))
        with self.assertRaises(sqlite3.IntegrityError):
            self.conn.execute(sql, (first["id"], "85010112345", "85010112345"))
        # Two customers may share CI until an operator merges them.
        self.conn.execute(sql, (second["id"], "85010112345", "85010112345"))

    def test_feature_flags_are_keyed_and_foreign_keys_are_clean(self):
        self.conn.execute(
            "INSERT INTO feature_flags (key, enabled) VALUES ('agent.v2', 0)"
        )
        with self.assertRaises(sqlite3.IntegrityError):
            self.conn.execute(
                "INSERT INTO feature_flags (key, enabled) VALUES ('agent.v2', 1)"
            )
        self.assertEqual(self.conn.execute("PRAGMA foreign_key_check").fetchall(), [])
