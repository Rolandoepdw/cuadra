"""V2 domain actions: handoff escalation linked to a deal, idempotently."""

import asyncio
import tempfile
import unittest
from pathlib import Path

from cuadra import config, db
from cuadra.agent import actions, events, outbox
from cuadra.agent.contracts import Intent, Understanding
from cuadra.agent.runtime import ToolSnapshot, TurnInput, handle_turn
from cuadra.domain import conversations


class V2EscalationActionTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._old_db = config.DB_PATH
        config.DB_PATH = Path(self._tmp.name) / "test.db"
        self.conn = db.connect()
        db.apply_migrations(self.conn)
        self.conn.execute(
            """INSERT INTO suppliers (id, name, telegram_id, delivery_zone)
               VALUES (1, 'TCP Uno', '111222333', 'La Habana')"""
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
        self.conn.execute(
            """INSERT INTO products
               (id, supplier_id, name, description, price, currency, commission,
                commission_currency, commission_type, stock, stock_reserved,
                status, specifications_json)
               VALUES (2, 1, 'Teclado Redragon', 'Teclado de prueba', 45.0,
                       'USD', 1.0, 'USD', 'FIXED', 5, 0, 'ACTIVE', '{}')"""
        )
        self.conn.commit()
        customer = conversations.get_or_create_customer(
            self.conn, "telegram", "actions-user", "Cliente Acciones"
        )
        self.conversation = conversations.get_or_create_open_conversation(
            self.conn, int(customer["id"]), "telegram", identity="userbot"
        )

    def tearDown(self):
        self.conn.close()
        config.DB_PATH = self._old_db
        self._tmp.cleanup()

    async def _understand(self, _context, _text):
        return Understanding(
            intent=Intent.PRICE,
            product_query="laptop",
            is_question=True,
            needs_evidence=True,
        )

    async def _tools_without_evidence(self, _context, _understanding):
        return ToolSnapshot(data={"focus_product_id": 1})

    async def _compose(self, *_args):
        return "Déjame confirmarlo con el almacén."

    def _turn(self, key: str, text: str = "¿La laptop tiene garantía de 2 años?") -> TurnInput:
        return TurnInput(
            conversation_id=int(self.conversation["id"]),
            text=text,
            turn_key=key,
            channel="telegram",
            account_id="cuadra",
            thread_id="thread-1",
        )

    def _run(self, key: str, text: str = "¿La laptop tiene garantía de 2 años?"):
        return asyncio.run(
            handle_turn(
                self.conn,
                self._turn(key, text),
                understand=self._understand,
                run_tools=self._tools_without_evidence,
                compose=self._compose,
            )
        )

    def test_handoff_creates_one_escalation_linked_to_one_deal(self):
        result = self._run("turn-1")
        self.assertEqual(result.decision.move.value, "HANDOFF")
        self.assertIsNotNone(result.escalation_id)
        escalation = self.conn.execute(
            "SELECT * FROM escalations WHERE id = ?", (result.escalation_id,)
        ).fetchone()
        self.assertEqual(escalation["product_id"], 1)
        self.assertEqual(escalation["supplier_id"], 1)
        self.assertEqual(escalation["status"], "PENDING")
        self.assertIsNotNone(escalation["deal_id"])
        deal = self.conn.execute(
            "SELECT * FROM deals WHERE id = ?", (escalation["deal_id"],)
        ).fetchone()
        self.assertEqual(deal["product_id"], 1)
        self.assertEqual(deal["status"], "OPEN")
        self.assertEqual(deal["channel_focus"], "telegram")
        self.assertEqual(result.state["mode"], "HANDOFF")
        self.assertEqual(result.state["deal_id"], deal["id"])
        conversation = conversations.get_conversation(
            self.conn, int(self.conversation["id"])
        )
        self.assertEqual(conversation["status"], "WAITING_TCP")
        types = [event["type"] for event in events.list_events(self.conn, self.conversation["id"])]
        self.assertIn("deal_linked", types)
        self.assertIn("handoff_started", types)
        self.assertEqual(len(outbox.list_outbox(self.conn)), 1)

    def test_price_objection_escalates_without_being_a_question(self):
        async def understand(_context, _text):
            return Understanding(
                intent=Intent.OBJECTION,
                objection="precio",
                is_question=False,
                needs_evidence=False,
            )

        result = asyncio.run(
            handle_turn(
                self.conn,
                self._turn("turn-1", "Está caro, ¿me haces un descuento?"),
                understand=understand,
                run_tools=self._tools_without_evidence,
                compose=self._compose,
            )
        )
        self.assertEqual(result.decision.move.value, "HANDLE_OBJECTION")
        self.assertTrue(result.decision.needs_supplier)
        self.assertIsNotNone(result.escalation_id)
        self.assertEqual(
            self.conn.execute("SELECT COUNT(*) FROM escalations").fetchone()[0], 1
        )

    def test_composer_failure_opens_a_visible_handoff_when_a_product_is_known(self):
        async def understand(_context, _text):
            return Understanding(intent=Intent.OTHER, product_query="laptop")

        async def failing(*_args):
            raise RuntimeError("model down")

        result = asyncio.run(
            handle_turn(
                self.conn,
                self._turn("turn-compose-fail", "Me interesa la laptop"),
                understand=understand,
                run_tools=self._tools_without_evidence,
                compose=failing,
            )
        )

        self.assertEqual(result.decision.move.value, "HANDOFF")
        self.assertIsNotNone(result.escalation_id)
        self.assertIn("proveedor", result.reply)
        conversation = conversations.get_conversation(
            self.conn, int(self.conversation["id"])
        )
        self.assertEqual(conversation["status"], "WAITING_TCP")
        types = [
            event["type"]
            for event in events.list_events(self.conn, int(self.conversation["id"]))
        ]
        self.assertIn("composer_failed", types)
        self.assertIn("handoff_started", types)

    def test_second_product_can_create_a_second_open_sale(self):
        slots = {
            "recipient_name": "Ana Prueba",
            "delivery_zone": "Playa",
            "delivery_address": "Calle 1 #2",
            "customer_phone": "55501234",
        }
        first, _deal, created_first = actions.confirm_sale(
            self.conn,
            self.conversation,
            product_id=1,
            quantity=1,
            slots=slots,
            turn_key="sale-1",
        )
        second, _deal2, created_second = actions.confirm_sale(
            self.conn,
            self.conversation,
            product_id=2,
            quantity=1,
            slots=slots,
            turn_key="sale-2",
        )
        self.assertTrue(created_first)
        self.assertTrue(created_second)
        self.assertNotEqual(first["id"], second["id"])
        self.assertEqual(
            self.conn.execute("SELECT COUNT(*) FROM sales").fetchone()[0], 2
        )

    def test_duplicate_turn_does_not_create_a_second_escalation(self):
        first = self._run("turn-1")
        second = self._run("turn-1")
        self.assertTrue(second.duplicate)
        self.assertEqual(second.escalation_id, None)
        count = self.conn.execute("SELECT COUNT(*) FROM escalations").fetchone()[0]
        self.assertEqual(count, 1)
        deals = self.conn.execute("SELECT COUNT(*) FROM deals").fetchone()[0]
        self.assertEqual(deals, 1)
        self.assertIsNotNone(first.escalation_id)

    def test_same_pending_question_reuses_the_escalation_and_deal(self):
        self._run("turn-1")
        self._run("turn-2")
        self.assertEqual(
            self.conn.execute("SELECT COUNT(*) FROM escalations").fetchone()[0], 1
        )
        self.assertEqual(
            self.conn.execute("SELECT COUNT(*) FROM deals").fetchone()[0], 1
        )

    def test_question_without_a_product_still_hands_off_without_escalation(self):
        async def no_tools(_context, _understanding):
            return ToolSnapshot()

        result = asyncio.run(
            handle_turn(
                self.conn,
                self._turn("turn-1", "¿Tienen garantía?"),
                understand=self._understand,
                run_tools=no_tools,
                compose=self._compose,
            )
        )
        self.assertEqual(result.decision.move.value, "HANDOFF")
        self.assertIsNone(result.escalation_id)
        self.assertEqual(
            self.conn.execute("SELECT COUNT(*) FROM escalations").fetchone()[0], 0
        )
        self.assertEqual(len(outbox.list_outbox(self.conn)), 1)
