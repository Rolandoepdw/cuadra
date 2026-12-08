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
from cuadra.ai import guardrails, llm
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
        self.conn.execute(
            """INSERT INTO llm_providers
               (id, name, kind, base_url, api_key, enabled)
               VALUES (1, 'Modelo de prueba', 'openai',
                       'http://model.test/v1', '', 1)"""
        )
        self.conn.execute(
            """INSERT INTO llm_models
               (id, provider_id, model_id, display_name, visible, available,
                priority, pinned)
               VALUES (1, 1, 'test-model', 'test-model', 1, 1, 10, 0)"""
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

    def test_map_intent_flags_an_affirmative(self):
        understanding = adapters.map_intent(
            self._intent(intencion="otro"), "Sí, dale"
        )
        self.assertTrue(understanding.confirms)

    def test_map_intent_flags_a_list_request_without_a_product(self):
        understanding = adapters.map_intent(
            self._intent(intencion="consulta_stock"), "¿Cuáles tienes disponibles?"
        )
        self.assertTrue(understanding.list_request)

    def test_map_intent_flags_a_generic_discovery_as_list_request(self):
        understanding = adapters.map_intent(
            self._intent(
                intencion="consulta_dato",
                datos_faltantes=["especificación", "modelo", "precio"],
            ),
            "Hola, busco una laptop para trabajo",
        )
        self.assertTrue(understanding.list_request)

    def test_tools_list_request_returns_catalog_candidates(self):
        run_tools = adapters.build_tools(self.conn, self.conversation)
        understanding = Understanding(
            intent=Intent.STOCK, list_request=True
        )
        snapshot = asyncio.run(
            run_tools(TurnContext(mode=Mode.DISCOVERY), understanding)
        )
        self.assertTrue(snapshot.data.get("candidates"))
        self.assertEqual(snapshot.data["candidates"][0]["id"], 1)
        self.assertIn("catalog.list", snapshot.evidence)

    def test_map_intent_maps_a_price_complaint_to_objection(self):
        understanding = adapters.map_intent(
            self._intent(intencion="queja", confianza=0.55),
            "Está caro, ¿me haces un descuento?",
        )
        self.assertEqual(understanding.intent, Intent.OBJECTION)
        self.assertEqual(understanding.objection, "precio")

    def test_map_intent_keeps_a_real_complaint_as_complaint(self):
        understanding = adapters.map_intent(
            self._intent(intencion="queja", confianza=0.9),
            "Nadie me responde, esto es una estafa",
        )
        self.assertEqual(understanding.intent, Intent.COMPLAINT)
        self.assertIsNone(understanding.objection)

    def test_map_intent_flags_abuse(self):
        understanding = adapters.map_intent(
            self._intent(intencion="otro"), "Eres un idiota, no me jodas"
        )
        self.assertTrue(understanding.abusive)

    def test_map_intent_maps_a_greeting_to_small_talk(self):
        understanding = adapters.map_intent(
            self._intent(intencion="otro"), "Hola, buenas tardes"
        )
        self.assertEqual(understanding.intent, Intent.SMALL_TALK)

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

    def _price_snapshot(self):
        run_tools = adapters.build_tools(self.conn, self.conversation)
        understanding = Understanding(
            intent=Intent.PRICE,
            product_query="laptop",
            is_question=True,
            needs_evidence=True,
        )
        return understanding, asyncio.run(
            run_tools(TurnContext(mode=Mode.DISCOVERY), understanding)
        )

    def test_compose_hydrates_search_candidates_without_internal_fields(self):
        self.conn.execute(
            """INSERT INTO products
               (id, supplier_id, category_id, name, description, price, currency,
                commission, commission_currency, commission_type, stock,
                stock_reserved, status, specifications_json)
               VALUES (2, 1, 1, 'Laptop ASUS ZenBook 14', 'Otra laptop', 980.0,
                       'USD', 1.0, 'USD', 'FIXED', 2, 0, 'ACTIVE',
                       '{"ram": "16 GB"}')"""
        )
        self.conn.commit()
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
        self.assertTrue(snapshot.data.get("candidates"))
        compose_mock = AsyncMock(return_value="Tenemos dos laptops.")
        with patch("cuadra.ai.llm.compose", new=compose_mock):
            compose = adapters.build_compose(
                self.conn, self.conversation, "busco una laptop"
            )
            reply = asyncio.run(
                compose(
                    TurnContext(mode=Mode.DISCOVERY),
                    understanding,
                    Decision(
                        mode_before=Mode.DISCOVERY,
                        mode_after=Mode.RECOMMENDATION,
                        move=Move.PROPOSE_OFFER,
                        reason="catalog candidates",
                    ),
                    snapshot,
                )
            )
        self.assertEqual(reply, "Tenemos dos laptops.")
        prompt = str(compose_mock.await_args.args[0])
        self.assertIn("Laptop Ultraligera", prompt)
        self.assertIn("Laptop ASUS ZenBook 14", prompt)
        extra = str(compose_mock.await_args.kwargs["extra"])
        self.assertIn("catalog.search", extra)
        self.assertIn("Laptop ASUS ZenBook 14", extra)

    def test_compose_retries_a_guardrail_violation_before_sending(self):
        understanding, snapshot = self._price_snapshot()
        compose_mock = AsyncMock(
            side_effect=[
                "La Laptop cuesta 999 USD.",
                "La Laptop cuesta 720 USD.",
            ]
        )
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
                        mode_after=Mode.DISCOVERY,
                        move=Move.ANSWER_QUESTION,
                        reason="direct question",
                    ),
                    snapshot,
                )
            )
        self.assertEqual(reply, "La Laptop cuesta 720 USD.")
        self.assertEqual(compose_mock.await_count, 2)
        self.assertIn(
            "REGLAS", compose_mock.await_args_list[1].kwargs["extra"].upper()
        )
        types = [event["type"] for event in events.list_events(self.conn, self.conversation_id)]
        self.assertIn("guardrail_violation", types)

    def test_internal_field_names_are_rejected(self):
        ok, reason = guardrails.validate_reply(
            "La zona_entrega es Playa.", {}
        )
        self.assertFalse(ok)
        self.assertEqual(reason, "internal_key")

    def test_delivered_order_cannot_be_reported_as_pending_dispatch(self):
        ok, reason = guardrails.validate_reply(
            "Tu pedido V-000001 ya fue entregado y está pendiente de despacho.",
            {"sale": {"status": "DELIVERED"}},
        )
        self.assertFalse(ok)
        self.assertEqual(reason, "order_status")

    def test_compose_retries_a_supplier_promise_without_escalation(self):
        understanding, snapshot = self._price_snapshot()
        compose_mock = AsyncMock(
            side_effect=[
                "Déjame verificarlo con el almacén y te confirmo.",
                "No puedo confirmarlo todavía.",
            ]
        )
        with patch("cuadra.ai.llm.compose", new=compose_mock):
            compose = adapters.build_compose(
                self.conn, self.conversation, "¿tiene garantía de 2 años?"
            )
            reply = asyncio.run(
                compose(
                    TurnContext(mode=Mode.DISCOVERY),
                    understanding,
                    Decision(
                        mode_before=Mode.DISCOVERY,
                        mode_after=Mode.HANDOFF,
                        move=Move.HANDOFF,
                        reason="question requires evidence",
                    ),
                    snapshot,
                )
            )
        self.assertEqual(reply, "No puedo confirmarlo todavía.")
        self.assertEqual(compose_mock.await_count, 2)
        second_extra = compose_mock.await_args_list[1].kwargs["extra"]
        self.assertIn("proveedor", second_extra.lower())

    def test_compose_fails_closed_after_the_second_violation(self):
        understanding, snapshot = self._price_snapshot()
        compose_mock = AsyncMock(
            side_effect=["La Laptop cuesta 999 USD.", "La Laptop cuesta 888 USD."]
        )
        with patch("cuadra.ai.llm.compose", new=compose_mock):
            compose = adapters.build_compose(
                self.conn, self.conversation, "cuanto cuesta la laptop"
            )
            with self.assertRaises(adapters.GuardrailViolation):
                asyncio.run(
                    compose(
                        TurnContext(mode=Mode.DISCOVERY),
                        understanding,
                        Decision(
                            mode_before=Mode.DISCOVERY,
                            mode_after=Mode.DISCOVERY,
                            move=Move.ANSWER_QUESTION,
                            reason="direct question",
                        ),
                        snapshot,
                    )
                )
        self.assertEqual(compose_mock.await_count, 2)
        violations = [
            event
            for event in events.list_events(self.conn, self.conversation_id)
            if event["type"] == "guardrail_violation"
        ]
        self.assertEqual(len(violations), 2)
        self.assertEqual(violations[-1]["payload"]["stage"], "failed")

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
            types,
            [
                "message_inbound",
                "facts_updated",
                "state_changed",
                "message_outbound",
            ],
        )

    def test_runtime_uses_the_catalog_model_and_records_both_attempts(self):
        nlu = (
            '{"intencion":"consulta_precio","producto":"laptop",'
            '"datos_faltantes":[],"confianza":0.95,"cantidad":null}'
        )
        chat = AsyncMock(side_effect=[nlu, "La Laptop cuesta 720 USD."])
        understand, run_tools, compose_turn = adapters.build_adapters(
            self.conn, self.conversation, "cuanto cuesta la laptop"
        )
        with patch("cuadra.ai.llm.chat", new=chat):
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
        attempts = self.conn.execute(
            "SELECT model_id, ok FROM llm_attempts ORDER BY id"
        ).fetchall()
        self.assertEqual(
            [(row["model_id"], row["ok"]) for row in attempts],
            [("test-model", 1), ("test-model", 1)],
        )

    def test_runtime_guardrail_failure_hands_off_with_a_safe_reply(self):
        classify = AsyncMock(
            return_value=self._intent(
                intencion="consulta_precio", producto="laptop", confianza=0.95
            )
        )
        compose = AsyncMock(
            side_effect=["La Laptop cuesta 999 USD.", "La Laptop cuesta 888 USD."]
        )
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
        self.assertIn("proveedor", result.reply)
        self.assertEqual(result.decision.move, Move.HANDOFF)
        queued = outbox.list_outbox(self.conn)
        self.assertEqual(len(queued), 1)
        self.assertEqual(queued[0]["payload"], {"text": result.reply})
        types = [
            event["type"]
            for event in events.list_events(self.conn, self.conversation_id)
        ]
        self.assertEqual(types.count("guardrail_violation"), 2)
        self.assertIn("composer_failed", types)
        self.assertIn("handoff_started", types)
        self.assertIn("message_outbound", types)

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
