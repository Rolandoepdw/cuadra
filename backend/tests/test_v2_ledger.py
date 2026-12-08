"""V2 ledger and fold: append, idempotency, replay and rebuildable state."""

import tempfile
import unittest
from pathlib import Path

from cuadra import config, db
from cuadra.agent import events, state
from cuadra.domain import conversations


class V2LedgerTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._old_db = config.DB_PATH
        config.DB_PATH = Path(self._tmp.name) / "test.db"
        self.conn = db.connect()
        db.apply_migrations(self.conn)
        customer = conversations.get_or_create_customer(
            self.conn, "telegram", "v2-ledger-user", "Cliente Ledger"
        )
        conversation = conversations.get_or_create_open_conversation(
            self.conn, customer["id"], "telegram", identity="userbot"
        )
        self.conversation_id = int(conversation["id"])

    def tearDown(self):
        self.conn.close()
        config.DB_PATH = self._old_db
        self._tmp.cleanup()

    def _append(self, event_type: str, payload: dict, key: str | None = None):
        return events.append_event(
            self.conn,
            self.conversation_id,
            event_type,
            payload,
            actor="bot",
            idempotency_key=key,
        )

    def test_append_is_idempotent_by_key(self):
        first = self._append("conversation_opened", {}, key="conv-open")
        second = self._append("conversation_opened", {}, key="conv-open")
        self.assertEqual(first["id"], second["id"])
        rows = events.list_events(self.conn, self.conversation_id)
        self.assertEqual(len(rows), 1)

    def test_fold_applies_state_changes_in_order(self):
        self._append("conversation_opened", {})
        self._append(
            "state_changed",
            {
                "mode": "CLOSING",
                "stage": "CONFIRM",
                "focus_product_id": None,
                "facts": {"zone": "Playa"},
            },
        )
        self._append("offer_set", {"offer": {"product_id": 7, "quantity": 1}})
        rows = events.list_events(self.conn, self.conversation_id)
        folded = state.fold(rows, conversation_id=self.conversation_id)
        self.assertEqual(folded["mode"], "CLOSING")
        self.assertEqual(folded["stage"], "CONFIRM")
        self.assertEqual(folded["facts"], {"zone": "Playa"})
        self.assertEqual(folded["pending_offer"]["product_id"], 7)
        self.assertEqual(folded["state_version"], 3)

    def test_projection_is_rebuildable_from_the_ledger(self):
        self._append("conversation_opened", {})
        self._append("facts_updated", {"facts": {"name": "Ana"}})
        state.project(self.conn, self.conversation_id)
        projected = state.get_state(self.conn, self.conversation_id)
        self.assertEqual(projected["facts"], {"name": "Ana"})

        self.conn.execute(
            "UPDATE conversation_state SET facts_json = '{}', state_version = 99 "
            "WHERE conversation_id = ?",
            (self.conversation_id,),
        )
        self.conn.commit()
        state.project(self.conn, self.conversation_id)
        rebuilt = state.get_state(self.conn, self.conversation_id)
        self.assertEqual(rebuilt["facts"], {"name": "Ana"})
        self.assertEqual(rebuilt["state_version"], 2)

    def test_projection_folds_more_than_a_thousand_events(self):
        self._append("offer_set", {"offer": {"product_id": 7, "quantity": 1}})
        self.conn.executemany(
            """INSERT INTO conversation_events
               (conversation_id, type, payload_json, actor)
               VALUES (?, 'message_inbound', '{"text":"hola"}', 'customer')""",
            [(self.conversation_id,)] * 1004,
        )
        self._append("facts_updated", {"facts": {"name": "Ana"}})
        self.conn.commit()

        state.project(self.conn, self.conversation_id)

        projected = state.get_state(self.conn, self.conversation_id)
        self.assertIsNotNone(projected)
        self.assertEqual(projected["pending_offer"]["product_id"], 7)
        self.assertEqual(projected["facts"], {"name": "Ana"})
        self.assertEqual(projected["state_version"], 1006)
        latest = self.conn.execute(
            "SELECT MAX(id) FROM conversation_events WHERE conversation_id = ?",
            (self.conversation_id,),
        ).fetchone()[0]
        self.assertEqual(projected["last_event_id"], latest)

    def test_a_newer_event_marks_the_projection_as_stale(self):
        self._append("conversation_opened", {})
        state.project(self.conn, self.conversation_id)
        self.assertIsNotNone(state.get_state(self.conn, self.conversation_id))

        self._append("facts_updated", {"facts": {"zone": "Playa"}})

        self.assertIsNone(state.get_state(self.conn, self.conversation_id))
        rebuilt = state.project(self.conn, self.conversation_id)
        self.assertEqual(rebuilt["facts"], {"zone": "Playa"})
        self.assertEqual(
            state.get_state(self.conn, self.conversation_id)["facts"],
            {"zone": "Playa"},
        )

    def test_unknown_event_is_rejected_without_writing(self):
        with self.assertRaises(ValueError):
            self._append("invented_event", {})
        self.assertEqual(events.list_events(self.conn, self.conversation_id), [])
