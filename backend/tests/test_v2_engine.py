"""V2 engine selection and the v1 turn lifecycle bridge."""

import asyncio
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, patch

from cuadra import config, db
from cuadra.agent import flags, inbound
from cuadra.agent.contracts import Understanding
from cuadra.agent.runtime import ToolSnapshot, TurnResult
from cuadra.ai import handlers
from cuadra.api import routes_conversations, routes_settings
from cuadra.api.models import ConversationEngineIn, EngineSettingsIn
from cuadra.domain import conversations, turns


class V2EngineFlagTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._old_db = config.DB_PATH
        self._old_engine = config.AGENT_ENGINE
        config.DB_PATH = Path(self._tmp.name) / "test.db"
        config.AGENT_ENGINE = "v1"
        self.conn = db.connect()
        db.apply_migrations(self.conn)
        customer = conversations.get_or_create_customer(
            self.conn, "telegram", "engine-user", "Cliente Engine"
        )
        self.conversation = conversations.get_or_create_open_conversation(
            self.conn, int(customer["id"]), "telegram", identity="userbot"
        )

    def tearDown(self):
        self.conn.close()
        config.DB_PATH = self._old_db
        config.AGENT_ENGINE = self._old_engine
        self._tmp.cleanup()

    def test_default_is_v1(self):
        self.assertEqual(flags.engine_for(self.conn, self.conversation), "v1")

    def test_settings_and_conversation_overrides_win(self):
        flags.set_engine(self.conn, "v2")
        self.assertEqual(flags.engine_for(self.conn, self.conversation), "v2")
        flags.set_conversation_engine(self.conn, self.conversation["id"], "v1")
        self.assertEqual(flags.engine_for(self.conn, self.conversation), "v1")
        flags.set_conversation_engine(self.conn, self.conversation["id"], None)
        self.assertEqual(flags.engine_for(self.conn, self.conversation), "v2")

    def test_invalid_engine_is_rejected(self):
        with self.assertRaises(ValueError):
            flags.set_engine(self.conn, "v3")
        with self.assertRaises(ValueError):
            flags.set_conversation_engine(self.conn, self.conversation["id"], "v3")

    def test_engine_api_switches_global_and_conversation(self):
        self.assertEqual(routes_settings.get_engine_settings()["engine"], "v1")
        self.assertEqual(
            routes_settings.set_engine_settings(
                EngineSettingsIn(engine="v2")
            )["engine"],
            "v2",
        )
        global_state = routes_conversations.get_conversation_engine(
            int(self.conversation["id"])
        )
        self.assertEqual(global_state["engine"], "v2")
        self.assertIsNone(global_state["override"])

        override = routes_conversations.set_conversation_engine(
            int(self.conversation["id"]),
            ConversationEngineIn(engine="v1"),
        )
        self.assertEqual(override["engine"], "v1")
        self.assertEqual(override["override"], "v1")
        self.assertEqual(override["global_engine"], "v2")

        cleared = routes_conversations.set_conversation_engine(
            int(self.conversation["id"]),
            ConversationEngineIn(engine=None),
        )
        self.assertEqual(cleared["engine"], "v2")
        self.assertIsNone(cleared["override"])


class V2EngineBridgeTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._old_db = config.DB_PATH
        self._old_engine = config.AGENT_ENGINE
        config.DB_PATH = Path(self._tmp.name) / "test.db"
        config.AGENT_ENGINE = "v2"
        self.conn = db.connect()
        db.apply_migrations(self.conn)
        customer = conversations.get_or_create_customer(
            self.conn, "telegram", "v2-bridge", "Cliente Bridge"
        )
        self.conversation = conversations.get_or_create_open_conversation(
            self.conn, int(customer["id"]), "telegram", identity="userbot"
        )
        inbound_message = conversations.add_message(
            self.conn,
            int(self.conversation["id"]),
            "INBOUND",
            "customer",
            body="Hola desde v1",
        )
        self.turn = turns.upsert_open_turn(
            self.conn,
            int(self.conversation["id"]),
            int(inbound_message["id"]),
            due_at=datetime.now(timezone.utc) - timedelta(seconds=30),
        )
        handlers.register()

    def tearDown(self):
        self.conn.close()
        config.DB_PATH = self._old_db
        config.AGENT_ENGINE = self._old_engine
        self._tmp.cleanup()

    def _factory(self, _conn, _conversation, _text):
        async def understand(_context, _text):
            return Understanding()

        async def run_tools(_context, _understanding):
            return ToolSnapshot()

        async def compose(_context, _understanding, _decision, _tools):
            return "Hola desde v2"

        return understand, run_tools, compose

    def test_process_turn_uses_v2_and_does_not_queue_v1_send(self):
        with patch(
            "cuadra.agent.inbound.adapters.build_adapters",
            side_effect=self._factory,
        ):
            asyncio.run(handlers.process_turn({"turn_id": self.turn["id"]}))

        outbound = self.conn.execute(
            "SELECT * FROM messages WHERE direction = 'OUTBOUND'"
        ).fetchone()
        self.assertIsNotNone(outbound)
        self.assertEqual(outbound["body"], "Hola desde v2")
        self.assertEqual(outbound["external_id"], f"turn:{self.turn['id']}")
        stored_turn = turns.get(self.conn, self.turn["id"])
        self.assertEqual(stored_turn["status"], "DONE")
        self.assertEqual(stored_turn["reply_message_id"], outbound["id"])
        self.assertEqual(
            self.conn.execute(
                "SELECT COUNT(*) FROM outbox WHERE status = 'PENDING'"
            ).fetchone()[0],
            1,
        )
        self.assertEqual(
            self.conn.execute(
                "SELECT COUNT(*) FROM jobs WHERE type = 'send_message'"
            ).fetchone()[0],
            0,
        )
        types = [
            row["type"]
            for row in self.conn.execute(
                "SELECT type FROM conversation_events ORDER BY id"
            ).fetchall()
        ]
        self.assertIn("message_outbound", types)

    def test_engine_bridge_helper_stores_the_reply(self):
        async def run():
            return await inbound.handle_turn(
                self.conn, self.conversation, self.turn
            )

        with patch(
            "cuadra.agent.inbound.adapters.build_adapters",
            side_effect=self._factory,
        ):
            result = asyncio.run(run())
        self.assertEqual(result.reply, "Hola desde v2")
        self.assertEqual(turns.get(self.conn, self.turn["id"])["status"], "DONE")

    def test_followups_queue_dispatch_and_escalation_once(self):
        result = TurnResult(
            conversation_id=int(self.conversation["id"]),
            reply="ok",
            decision=None,
            state={},
            outbox_id=1,
            sale_id=7,
            sale_status="PENDING_DISPATCH",
            escalation_id=3,
        )
        runtime_turn = AsyncMock(return_value=result)
        with (
            patch(
                "cuadra.agent.inbound.adapters.build_adapters",
                return_value=(None, None, None),
            ),
            patch("cuadra.agent.inbound.runtime.handle_turn", new=runtime_turn),
        ):
            asyncio.run(inbound.handle_turn(self.conn, self.conversation, self.turn))
            asyncio.run(inbound.handle_turn(self.conn, self.conversation, self.turn))

        jobs = self.conn.execute(
            "SELECT type, payload_json FROM jobs ORDER BY id"
        ).fetchall()
        self.assertEqual([row["type"] for row in jobs], ["send_escalation", "dispatch_sale"])
        self.assertIn('"escalation_id": 3', jobs[0]["payload_json"])
        self.assertIn('"sale_id": 7', jobs[1]["payload_json"])
