"""V2 adapters: real NLU, catalog evidence and composition behind the runtime."""

import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from cuadra import config, db
from cuadra.agent import adapters, events, outbox
from cuadra.agent.contracts import (
    Decision,
    Intent,
    Mode,
    Move,
    TurnContext,
    Understanding,
)
from cuadra.agent.runtime import TurnInput, handle_turn
from cuadra.ai import llm
from cuadra.domain import conversations


class V2AdapterTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._old_db = config.DB_PATH
        config.DB_PATH = Path(self._tmp.name) / "test.db"
        self.conn = db.connect()
        db.apply_migrations(self.conn)
        self._seed()
        customer = conversations.get_or_create_customer(
            self.conn, "telegram", "v2-adapter-user", "Cliente Adaptador"
        )
        conversation = conversations.get_or_create_open_conversation(
            self.conn, customer["id"], "telegram", identity="userbot"
        )
        self.conversation = conversation
        self.conversation_id = int(conversation["id"])

    def tearDown(self):
        self.conn.close()
        config.DB_PATH = self._old_db
        self._tmp.cleanup()

    def _seed(self):
        self.conn.execute(
            """INSERT INTO suppliers (id, name, telegram_id, delivery_zone)
               VALUES (1, 'TCP Uno', '111222333', 'La Habana')"""
        )
        self.conn.execute("INSERT INTO categories (id, name) VALUES (1, 'tecnologia')")
        self.conn.execute(
            """INSERT INTO products
               (id, supplier_id, category_id, name, description, price, currency,
                commission, commission_currency, commission_type, stock,
                stock_reserved, status, specifications_json)
               VALUES (1, 1, 1, 'Laptop Ultraligera', 'Laptop de prueba', 720.0,
                       'USD', 1.0, 'USD', 'FIXED', 3, 0, 'ACTIVE',
                       '{"garantia": "3 meses"}')"""
        )
        self.conn.commit()

    def _turn_input(self, text: str, key: str = "turn-1") -> TurnInput:
        return TurnInput(
            conversation_id=self.conversation_id,
            text=text,
            turn_key=key,
            channel="telegram",
            account_id="cuadra",
            thread_id="thread-1",
        )

    def _intent(self, **overrides) -> llm.Intent:
        values = {
            "intencion": "otro",
            "producto": None,
            "datos_faltantes": [],
            "confianza": 0.8,
            "cantidad": None,
        }
        values.update(overrides)
        return llm.Intent(**values)

    def test_map_intent_marks_questions_and_keeps_the_product_query(self):
        understanding = adapters.map_intent(
            self._intent(
                intencion="consulta_precio",
                producto="laptop",
                confianza=0.91,
            )
        )
        self.assertEqual(understanding.intent, Intent.PRICE)
        self.assertEqual(understanding.product_query, "laptop")
        self.assertTrue(understanding.is_question)
        self.assertTrue(understanding.needs_evidence)
        self.assertEqual(understanding.confidence, 0.91)

    def test_map_intent_flags_an_explicit_rejection(self):
        understanding = adapters.map_intent(
            self._intent(intencion="otro"), "Mejor no, ya no quiero comprar."
        )
        self.assertTrue(understanding.rejected)

    def test_understand_uses_the_real_nlu_task(self):
        classify = AsyncMock(
            return_value=self._intent(intencion="comprar", producto="laptop")
        )
        with patch("cuadra.ai.llm.classify_light", new=classify):
            understand = adapters.build_understand(self.conn, self.conversation)
            understanding = asyncio.run(
                understand(TurnContext(mode=Mode.DISCOVERY), "me llevo la laptop")
            )
        self.assertEqual(understanding.intent, Intent.BUY)
        self.assertEqual(understanding.product_query, "laptop")
        classify.assert_awaited_once()

    def test_tools_resolve_one_product_with_catalog_evidence(self):
        run_tools = adapters.build_tools(self.conn, self.conversation)
        understanding = Understanding(
            intent=Intent.PRICE,
            product_query="laptop",
            is_question=True,
            needs_evidence=True,
        )
        snapshot = asyncio.run(
            run_tools(TurnContext(mode=Mode.DISCOVERY), understanding)
        )
        self.assertEqual(snapshot.data["focus_product_id"], 1)
        self.assertEqual(snapshot.data["product"]["precio"], 720.0)
        self.assertIn("catalog.get", snapshot.evidence)
        self.assertIn("catalog.price", snapshot.evidence)

    def test_tools_without_a_match_leave_evidence_empty(self):
        run_tools = adapters.build_tools(self.conn, self.conversation)
        understanding = Understanding(
            intent=Intent.PRICE,
            product_query="nevera inexistente",
            is_question=True,
            needs_evidence=True,
        )
        snapshot = asyncio.run(
            run_tools(TurnContext(mode=Mode.DISCOVERY), understanding)
        )
        self.assertNotIn("focus_product_id", snapshot.data)
        self.assertEqual(snapshot.evidence, ())

    def test_compose_receives_the_decision_and_the_public_evidence(self):
        run_tools = adapters.build_tools(self.conn, self.conversation)
        understanding = Understanding(
            intent=Intent.PRICE,
            product_query="laptop",
            is_question=True,
            needs_evidence=True,
        )
        snapshot = asyncio.run(
            run_tools(TurnContext(mode=Mode.DISCOVERY), understanding)
        )
        compose_mock = AsyncMock(return_value="La Laptop cuesta 720 USD.")
        with patch("cuadra.ai.llm.compose", new=compose_mock):
            compose = adapters.build_compose(
                self.conn, self.conversation, "cuanto cuesta la laptop"
            )
            reply = asyncio.run(
                compose(
                    TurnContext(mode=Mode.DISCOVERY),
                    understanding,
                    Decision(
                        mode_before=Mode.DISCOVERY,
                        mode_after=Mode.RECOMMENDATION,
                        move=Move.ANSWER_QUESTION,
                        reason="direct question",
                    ),
                    snapshot,
                )
            )
        self.assertEqual(reply, "La Laptop cuesta 720 USD.")
        args, kwargs = compose_mock.await_args
        self.assertEqual(kwargs["conversation_id"], self.conversation_id)
        self.assertIn("ANSWER_QUESTION", kwargs["extra"])
        self.assertIn("720", str(args[0]))

    def test_runtime_with_real_adapters_answers_with_catalog_evidence(self):
        classify = AsyncMock(
            return_value=self._intent(
                intencion="consulta_precio", producto="laptop", confianza=0.95
            )
        )
        compose = AsyncMock(return_value="La Laptop cuesta 720 USD.")
        understand, run_tools, compose_turn = adapters.build_adapters(
            self.conn, self.conversation, "cuanto cuesta la laptop"
        )
        with (
            patch("cuadra.ai.llm.classify_light", new=classify),
            patch("cuadra.ai.llm.compose", new=compose),
        ):
            result = asyncio.run(
                handle_turn(
                    self.conn,
                    self._turn_input("cuanto cuesta la laptop"),
                    understand=understand,
                    run_tools=run_tools,
                    compose=compose_turn,
                )
            )
        self.assertEqual(result.decision.move, Move.ANSWER_QUESTION)
        self.assertEqual(result.state["focus_product_id"], 1)
        self.assertEqual(result.state["mode"], "DISCOVERY")
        self.assertEqual(result.reply, "La Laptop cuesta 720 USD.")
        queued = outbox.list_outbox(self.conn)
        self.assertEqual(queued[0]["payload"], {"text": "La Laptop cuesta 720 USD."})
        types = [event["type"] for event in events.list_events(self.conn, self.conversation_id)]
        self.assertEqual(
            types, ["message_inbound", "state_changed", "message_outbound"]
        )

    def test_runtime_with_real_adapters_hands_off_when_the_catalog_has_no_match(self):
        classify = AsyncMock(
            return_value=self._intent(
                intencion="consulta_precio", producto="nevera", confianza=0.9
            )
        )
        compose = AsyncMock(return_value="Déjame confirmarte ese dato.")
        understand, run_tools, compose_turn = adapters.build_adapters(
            self.conn, self.conversation, "cuanto cuesta la nevera"
        )
        with (
            patch("cuadra.ai.llm.classify_light", new=classify),
            patch("cuadra.ai.llm.compose", new=compose),
        ):
            result = asyncio.run(
                handle_turn(
                    self.conn,
                    self._turn_input("cuanto cuesta la nevera"),
                    understand=understand,
                    run_tools=run_tools,
                    compose=compose_turn,
                )
            )
        self.assertEqual(result.decision.move, Move.HANDOFF)
        self.assertEqual(result.state["mode"], "HANDOFF")
        self.assertEqual(len(outbox.list_outbox(self.conn)), 1)
