"""V2 model gateway: ordered list, pin, deadline, advance and attempts."""

import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from cuadra import config, db
from cuadra.agent import model_gateway
from cuadra.ai import llm
from cuadra.domain import conversations, settings


class V2ModelGatewayTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._old_db = config.DB_PATH
        config.DB_PATH = Path(self._tmp.name) / "test.db"
        self.conn = db.connect()
        db.apply_migrations(self.conn)
        self.conn.execute(
            """INSERT INTO llm_providers
               (id, name, kind, base_url, api_key, enabled)
               VALUES (1, 'Remoto', 'openai', 'http://models.test/v1', 'k', 1)"""
        )
        self.conn.execute(
            """INSERT INTO llm_providers
               (id, name, kind, base_url, api_key, enabled)
               VALUES (2, 'Apagado', 'openai', 'http://off.test/v1', '', 0)"""
        )
        self.conn.commit()
        customer = conversations.get_or_create_customer(
            self.conn, "telegram", "gateway-user", "Cliente Gateway"
        )
        self.conversation = conversations.get_or_create_open_conversation(
            self.conn, int(customer["id"]), "telegram", identity="userbot"
        )

    def tearDown(self):
        self.conn.close()
        config.DB_PATH = self._old_db
        self._tmp.cleanup()

    def _model(
        self,
        model_id: str,
        *,
        priority: int = 100,
        pinned: int = 0,
        visible: int = 1,
        available: int = 1,
        provider_id: int = 1,
    ) -> int:
        cur = self.conn.execute(
            """INSERT INTO llm_models
               (provider_id, model_id, display_name, visible, available,
                priority, pinned)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (provider_id, model_id, model_id, visible, available, priority, pinned),
        )
        self.conn.commit()
        return int(cur.lastrowid)

    def _complete(self, **kwargs):
        deadline = kwargs.pop("deadline_s", 30)
        return asyncio.run(
            model_gateway.complete(
                self.conn,
                [{"role": "user", "content": "hola"}],
                deadline_s=deadline,
                **kwargs,
            )
        )

    def test_pinned_model_goes_first_then_priority(self):
        self._model("normal", priority=10)
        self._model("urgente", priority=5)
        self._model("fijado", priority=999, pinned=1)
        order = [choice.model_id for choice in model_gateway.ordered_models(self.conn)]
        self.assertEqual(order, ["fijado", "urgente", "normal"])

    def test_active_model_goes_first(self):
        self._model("normal", priority=10)
        chosen = self._model("elegido", priority=999)
        settings.set(
            self.conn, settings.LLM_ACTIVE_MODEL_KEY, str(chosen)
        )
        order = [choice.model_id for choice in model_gateway.ordered_models(self.conn)]
        self.assertEqual(order[0], "elegido")
        self.assertIn("normal", order)

    def test_unusable_rows_are_not_offered(self):
        self._model("ok", priority=10)
        self._model("oculto", visible=0)
        self._model("sin_bajar", available=0)
        self._model("proveedor_apagado", provider_id=2)
        order = [choice.model_id for choice in model_gateway.ordered_models(self.conn)]
        self.assertEqual(order, ["ok"])

    def test_empty_catalog_is_a_configuration_error(self):
        with self.assertRaises(model_gateway.GatewayConfigError):
            self._complete()

    def test_transport_failure_advances_to_the_next_model(self):
        self._model("primero", priority=10)
        self._model("segundo", priority=20)
        chat = AsyncMock(side_effect=[llm.LLMUnavailable("down"), "respuesta"])
        with patch("cuadra.agent.model_gateway.llm.chat", new=chat):
            response = self._complete(conversation_id=1)
        self.assertEqual(response.content, "respuesta")
        self.assertEqual(response.model, "segundo")
        self.assertEqual(response.attempts, 2)
        self.assertEqual(
            [row["model_id"] for row in self._attempts()], ["primero", "segundo"]
        )
        self.assertEqual([row["ok"] for row in self._attempts()], [0, 1])

    def test_all_models_fail_and_the_turn_fails(self):
        self._model("uno", priority=10)
        self._model("dos", priority=20)
        chat = AsyncMock(
            side_effect=[
                llm.LLMUnavailable("down"),
                llm.LLMUnavailable("still down"),
            ]
        )
        with patch("cuadra.agent.model_gateway.llm.chat", new=chat):
            with self.assertRaises(model_gateway.GatewayUnavailable):
                self._complete(conversation_id=1)
        rows = self._attempts()
        self.assertEqual(len(rows), 2)
        self.assertEqual([row["ok"] for row in rows], [0, 0])
        self.assertIn("down", rows[0]["error"])

    def test_expired_deadline_tries_nothing(self):
        self._model("uno")
        chat = AsyncMock(return_value="no deberia llamarse")
        with patch("cuadra.agent.model_gateway.llm.chat", new=chat):
            with self.assertRaises(model_gateway.GatewayDeadlineExceeded):
                self._complete(deadline_s=0)
        chat.assert_not_awaited()
        self.assertEqual(self._attempts(), [])

    def test_success_records_the_attempt(self):
        model_db_id = self._model("modelo", priority=7)
        chat = AsyncMock(return_value="lista")
        with patch("cuadra.agent.model_gateway.llm.chat", new=chat):
            response = self._complete(
                conversation_id=int(self.conversation["id"])
            )
        self.assertEqual(response.model_db_id, model_db_id)
        row = self._attempts()[0]
        self.assertEqual(row["provider"], "Remoto")
        self.assertEqual(row["model_id"], "modelo")
        self.assertEqual(row["priority"], 7)
        self.assertEqual(row["conversation_id"], int(self.conversation["id"]))
        self.assertEqual(row["attempt"], 1)

    def _attempts(self):
        return [
            dict(row)
            for row in self.conn.execute(
                "SELECT * FROM llm_attempts ORDER BY id"
            ).fetchall()
        ]


class V2GatewayChatFnTests(unittest.TestCase):
    def test_chat_fn_adapts_the_compose_seam(self):
        response = model_gateway.GatewayResponse(
            content="ok",
            model="m",
            provider="p",
            model_db_id=1,
            attempts=1,
            latency_ms=1,
        )
        complete = AsyncMock(return_value=response)
        with patch("cuadra.agent.model_gateway.complete", new=complete):
            send = model_gateway.chat_fn(object(), conversation_id=4)
            text = asyncio.run(
                send(
                    [{"role": "user", "content": "hola"}],
                    purpose="compose",
                    conversation_id=4,
                )
            )
        self.assertEqual(text, "ok")
        self.assertEqual(complete.await_args.kwargs["conversation_id"], 4)
