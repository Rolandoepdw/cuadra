"""V2 minimum turn runtime: ledger, policy, tools, composition and outbox."""

import asyncio
import tempfile
import unittest
from pathlib import Path

from cuadra import config, db
from cuadra.agent import events, outbox, state
from cuadra.agent.contracts import Intent, Mode, Move, Understanding
from cuadra.agent.runtime import ToolSnapshot, TurnInput, handle_turn
from cuadra.domain import conversations


class V2RuntimeTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._old_db = config.DB_PATH
        config.DB_PATH = Path(self._tmp.name) / "test.db"
        self.conn = db.connect()
        db.apply_migrations(self.conn)
        customer = conversations.get_or_create_customer(
            self.conn, "telegram", "v2-runtime-user", "Cliente Runtime"
        )
        conversation = conversations.get_or_create_open_conversation(
            self.conn, customer["id"], "telegram", identity="userbot"
        )
        self.conversation_id = int(conversation["id"])

    def tearDown(self):
        self.conn.close()
        config.DB_PATH = self._old_db
        self._tmp.cleanup()

    def _input(self, key: str = "turn-1", text: str = "Hola") -> TurnInput:
        return TurnInput(
            conversation_id=self.conversation_id,
            text=text,
            turn_key=key,
            channel="telegram",
            account_id="cuadra",
            thread_id="thread-1",
        )

    def _run(self, understanding: Understanding, tools=None, compose=None, key="turn-1"):
        async def understand_fn(_context, _text):
            return understanding

        async def tools_fn(_context, _understanding):
            return tools or ToolSnapshot()

        async def compose_fn(_context, _understanding, _decision, _tools):
            return "respuesta"

        return asyncio.run(
            handle_turn(
                self.conn,
                self._input(key),
                understand=understand_fn,
                run_tools=tools_fn,
                compose=compose or compose_fn,
            )
        )

    def test_turn_persists_ledger_state_and_outbox(self):
        result = self._run(Understanding(intent=Intent.SMALL_TALK))
        self.assertFalse(result.duplicate)
        self.assertEqual(result.reply, "respuesta")
        types = [event["type"] for event in events.list_events(self.conn, self.conversation_id)]
        self.assertEqual(
            types,
            ["message_inbound", "state_changed", "message_outbound"],
        )
        projected = state.get_state(self.conn, self.conversation_id)
        self.assertEqual(projected["mode"], "DISCOVERY")
        queued = outbox.list_outbox(self.conn)
        self.assertEqual(len(queued), 1)
        self.assertEqual(queued[0]["status"], "PENDING")
        self.assertEqual(queued[0]["payload"], {"text": "respuesta"})

    def test_duplicate_turn_returns_existing_outbox_without_recomposing(self):
        calls = 0

        async def compose_fn(*_args):
            nonlocal calls
            calls += 1
            return "respuesta"

        first = self._run(Understanding(intent=Intent.SMALL_TALK), compose=compose_fn)
        second = self._run(Understanding(intent=Intent.SMALL_TALK), compose=compose_fn)
        self.assertEqual(first.outbox_id, second.outbox_id)
        self.assertTrue(second.duplicate)
        self.assertEqual(calls, 1)
        self.assertEqual(len(events.list_events(self.conn, self.conversation_id)), 3)

    def test_question_without_evidence_hands_off(self):
        result = self._run(
            Understanding(
                intent=Intent.PRICE,
                is_question=True,
                needs_evidence=True,
            )
        )
        self.assertEqual(result.decision.move, Move.HANDOFF)
        self.assertEqual(result.state["mode"], "HANDOFF")

    def test_question_with_evidence_answers(self):
        result = self._run(
            Understanding(
                intent=Intent.PRICE,
                is_question=True,
                needs_evidence=True,
            ),
            tools=ToolSnapshot(evidence=("catalog.price",), data={"price": 100}),
        )
        self.assertEqual(result.decision.move, Move.ANSWER_QUESTION)
        self.assertEqual(result.decision.evidence, ("catalog.price",))

    def test_pending_offer_with_missing_data_moves_to_closing(self):
        events.append_event(
            self.conn,
            self.conversation_id,
            "conversation_opened",
            {},
            actor="system",
        )
        events.append_event(
            self.conn,
            self.conversation_id,
            "offer_set",
            {"offer": {"product_id": 1, "quantity": 1}},
            actor="bot",
        )
        state.project(self.conn, self.conversation_id)
        result = self._run(
            Understanding(
                intent=Intent.BUY,
                missing_fields=("zone", "address"),
            )
        )
        self.assertEqual(result.decision.move, Move.ASK_DATA)
        self.assertEqual(result.state["mode"], "CLOSING")

    def test_composer_failure_sends_a_safe_reply_and_alerts(self):
        async def failing(*_args):
            raise RuntimeError("model down")

        result = self._run(Understanding(intent=Intent.SMALL_TALK), compose=failing)

        self.assertTrue(result.reply)
        self.assertEqual(result.state["mode"], "DISCOVERY")
        queued = outbox.list_outbox(self.conn)
        self.assertEqual(len(queued), 1)
        self.assertEqual(queued[0]["payload"], {"text": result.reply})
        types = [
            event["type"]
            for event in events.list_events(self.conn, self.conversation_id)
        ]
        self.assertIn("composer_failed", types)
        self.assertIn("message_outbound", types)
        alert = self.conn.execute(
            "SELECT * FROM alerts WHERE kind = 'composer_failed'"
        ).fetchone()
        self.assertIsNotNone(alert)
        self.assertIn("RuntimeError", alert["details_json"])
