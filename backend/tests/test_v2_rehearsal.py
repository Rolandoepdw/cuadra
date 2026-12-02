"""Operational rehearsal: v2 turn -> outbox -> sale -> TCP job -> escalation."""

import asyncio
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from cuadra import config, db
from cuadra.agent import adapters, worker
from cuadra.agent.contracts import Intent, Understanding
from cuadra.agent.runtime import ToolSnapshot
from cuadra.ai import handlers, queue
from cuadra.domain import conversations, turns


class V2OperationalRehearsalTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._old_db = config.DB_PATH
        self._old_engine = config.AGENT_ENGINE
        config.DB_PATH = Path(self._tmp.name) / "test.db"
        config.AGENT_ENGINE = "v2"
        self.conn = db.connect()
        db.apply_migrations(self.conn)
        self.conn.execute(
            """INSERT INTO suppliers
               (id, name, telegram_id, telegram_peer_id, delivery_zone)
               VALUES (1, 'TCP Uno', '111222333', '999999', 'La Habana')"""
        )
        self.conn.execute("INSERT INTO zones (id, name, active) VALUES (1, 'Playa', 1)")
        self.conn.execute(
            "INSERT INTO supplier_delivery_zones (supplier_id, zone_id) VALUES (1, 1)"
        )
        self.conn.execute(
            """INSERT INTO products
               (id, supplier_id, name, description, price, currency, commission,
                commission_currency, commission_type, stock, stock_reserved,
                status, specifications_json)
               VALUES (1, 1, 'Laptop Ultraligera', 'Laptop de prueba', 720.0,
                       'USD', 1.0, 'USD', 'FIXED', 3, 0, 'ACTIVE', '{}')"""
        )
        self.conn.commit()
        customer = conversations.get_or_create_customer(
            self.conn, "telegram", "rehearsal-user", "Ana Prueba"
        )
        self.conversation = conversations.get_or_create_open_conversation(
            self.conn, int(customer["id"]), "telegram", identity="userbot"
        )
        self.tools = adapters.build_tools(self.conn, self.conversation)
        self.customer_sent: list[str] = []
        self.tcp_sent: list[str] = []
        handlers.register()

    def tearDown(self):
        self.conn.close()
        config.DB_PATH = self._old_db
        config.AGENT_ENGINE = self._old_engine
        self._tmp.cleanup()

    def _turn(self, text: str) -> dict:
        message = conversations.add_message(
            self.conn,
            int(self.conversation["id"]),
            "INBOUND",
            "customer",
            body=text,
        )
        return turns.upsert_open_turn(
            self.conn,
            int(self.conversation["id"]),
            int(message["id"]),
            due_at=datetime.now(timezone.utc) - timedelta(seconds=30),
        )

    def _run(self, text, understanding, *, tools=None, reply="ok"):
        turn = self._turn(text)

        def factory(conn, conversation, _text):
            async def understand(_context, _text):
                return understanding

            async def run_tools(context, understanding):
                if tools is not None:
                    return tools
                return await self.tools(context, understanding)

            async def compose(*_args):
                return reply

            return understand, run_tools, compose

        with patch(
            "cuadra.agent.inbound.adapters.build_adapters",
            side_effect=factory,
        ):
            asyncio.run(handlers.process_turn({"turn_id": turn["id"]}))
        return turns.get(self.conn, turn["id"])

    def _flush_customer_outbox(self):
        async def send(message):
            self.customer_sent.append(message["payload"]["text"])
            return f"customer-{len(self.customer_sent)}"

        asyncio.run(worker.deliver_due(self.conn, send=send))

    def _process_job(self, job_type: str) -> None:
        row = self.conn.execute(
            "SELECT * FROM jobs WHERE type = ? ORDER BY id DESC LIMIT 1",
            (job_type,),
        ).fetchone()
        self.assertIsNotNone(row, f"missing {job_type} job")
        asyncio.run(queue._process(dict(row)))

    def _fake_adapter(self):
        class FakeAdapter:
            async def send_text(inner_self, target, text):
                self.tcp_sent.append(text)
                return f"tcp-{len(self.tcp_sent)}"

        return FakeAdapter()

    def test_full_sale_dispatch_then_escalation(self):
        self._run(
            "Quiero la laptop",
            Understanding(intent=Intent.BUY, product_query="laptop", quantity=1),
            reply="La Laptop cuesta 720 USD.",
        )
        self._run(
            "Me llamo Ana Prueba, zona Playa, Calle 1 #2, mi teléfono es 55500001",
            Understanding(),
            reply="¿Confirmas el pedido?",
        )
        self._flush_customer_outbox()
        self.assertEqual(len(self.customer_sent), 2)

        confirmed = self._run(
            "Sí, dale",
            Understanding(intent=Intent.OTHER, confirms=True),
            reply="Pedido confirmado.",
        )
        self.assertEqual(confirmed["status"], "DONE")
        self._flush_customer_outbox()
        self.assertEqual(len(self.customer_sent), 3)
        sale = self.conn.execute("SELECT * FROM sales").fetchone()
        self.assertEqual(sale["status"], "PENDING_DISPATCH")
        self.assertIsNotNone(sale["deal_id"])

        with patch(
            "cuadra.channels.get_adapter",
            return_value=self._fake_adapter(),
        ):
            self._process_job("dispatch_sale")

        sale = self.conn.execute("SELECT * FROM sales").fetchone()
        self.assertEqual(sale["status"], "DISPATCHED")
        self.assertEqual(sale["tcp_message_id"], "tcp-1")
        self.assertEqual(len(self.tcp_sent), 1)
        self.assertIn(sale["order_code"], self.tcp_sent[0])

        self._run(
            "¿La laptop tiene garantía de 2 años?",
            Understanding(
                intent=Intent.PRICE,
                is_question=True,
                needs_evidence=True,
            ),
            tools=ToolSnapshot(data={"focus_product_id": 1}),
            reply="Déjame confirmarlo con el almacén.",
        )
        self._flush_customer_outbox()
        escalation = self.conn.execute("SELECT * FROM escalations").fetchone()
        self.assertIsNotNone(escalation)
        self.assertEqual(escalation["status"], "PENDING")
        self.assertEqual(escalation["deal_id"] is not None, True)

        with patch(
            "cuadra.channels.get_adapter",
            return_value=self._fake_adapter(),
        ):
            self._process_job("send_escalation")

        escalation = self.conn.execute("SELECT * FROM escalations").fetchone()
        self.assertIsNotNone(escalation["tcp_message_sent"])
        self.assertEqual(len(self.tcp_sent), 2)
        self.assertIn(escalation["question"], escalation["tcp_message_sent"])
        sent = self.conn.execute(
            """SELECT COUNT(*) FROM events
                WHERE type = 'escalation_sent' AND entity = 'escalations'"""
        ).fetchone()[0]
        self.assertEqual(sent, 1)
        self.assertEqual(
            self.conn.execute(
                "SELECT COUNT(*) FROM outbox WHERE status != 'SENT'"
            ).fetchone()[0],
            0,
        )
        self.assertEqual(
            self.conn.execute(
                "SELECT COUNT(*) FROM jobs WHERE status = 'FAILED'"
            ).fetchone()[0],
            0,
        )
