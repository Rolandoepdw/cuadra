"""V2 sale flow: offer, deterministic data capture and idempotent closing."""

import asyncio
import tempfile
import unittest
from pathlib import Path

from cuadra import config, db
from cuadra.agent import adapters, eval_runner, events, outbox
from cuadra.agent.contracts import Intent, Understanding
from cuadra.agent.evaluation import Scenario
from cuadra.agent.runtime import TurnInput, handle_turn
from cuadra.domain import conversations


class V2SaleFlowTests(unittest.TestCase):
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
        self.conn.commit()
        customer = conversations.get_or_create_customer(
            self.conn, "telegram", "sale-user", None
        )
        self.conversation = conversations.get_or_create_open_conversation(
            self.conn, int(customer["id"]), "telegram", identity="userbot"
        )
        self.tools = adapters.build_tools(self.conn, self.conversation)

    def tearDown(self):
        self.conn.close()
        config.DB_PATH = self._old_db
        self._tmp.cleanup()

    def _understand(self, text: str) -> Understanding:
        lowered = text.lower()
        if "quiero 4 laptops" in lowered:
            return Understanding(
                intent=Intent.BUY, product_query="laptop", quantity=4
            )
        if "quiero la laptop" in lowered:
            return Understanding(
                intent=Intent.BUY, product_query="laptop", quantity=1
            )
        if lowered.startswith("sí") or lowered.startswith("si"):
            return Understanding(intent=Intent.OTHER, confirms=True)
        if "no, gracias" in lowered:
            return Understanding(intent=Intent.OTHER, rejected=True)
        return Understanding(intent=Intent.OTHER)

    async def _understand_fn(self, _context, text):
        return self._understand(text)

    async def _compose(self, _context, _understanding, decision, _tools):
        replies = {
            "PROPOSE_OFFER": "La Laptop cuesta 720 USD.",
            "ASK_DATA": "¿Me compartes los datos de entrega?",
            "ASK_CLARIFY": "¿Confirmas el pedido?",
            "CONFIRM_SALE": "Pedido confirmado.",
            "RESPECT_REJECTION": "Entendido, no insisto.",
        }
        return replies.get(decision.move.value, "respuesta")

    def _run(self, key: str, text: str):
        return asyncio.run(
            handle_turn(
                self.conn,
                TurnInput(
                    conversation_id=int(self.conversation["id"]),
                    text=text,
                    turn_key=key,
                    channel="telegram",
                    account_id="cuadra",
                    thread_id="thread-1",
                ),
                understand=self._understand_fn,
                run_tools=self.tools,
                compose=self._compose,
            )
        )

    def test_offer_capture_confirm_creates_one_sale_and_wins_the_deal(self):
        offered = self._run("turn-1", "Quiero la laptop")
        self.assertEqual(offered.decision.move.value, "PROPOSE_OFFER")
        self.assertIsNotNone(offered.state["pending_offer"])
        deal_id = offered.state["deal_id"]
        self.assertIsNotNone(deal_id)

        captured = self._run(
            "turn-2",
            "Me llamo Ana Prueba, zona Playa, Calle 1 #2, mi teléfono es 55500001",
        )
        self.assertEqual(captured.decision.move.value, "ASK_CLARIFY")
        self.assertEqual(captured.state["facts"]["zone_name"], "Playa")
        self.assertEqual(captured.state["facts"]["customer_name"], "Ana Prueba")
        self.assertIn("Calle 1", captured.state["facts"]["delivery_address"])
        self.assertEqual(captured.state["facts"]["customer_phone"], "+53 55500001")

        confirmed = self._run("turn-3", "Sí, dale")
        self.assertEqual(confirmed.decision.move.value, "CONFIRM_SALE")
        self.assertIsNotNone(confirmed.sale_id)
        self.assertTrue(confirmed.order_code.startswith("V-"))
        self.assertIsNone(confirmed.state["pending_offer"])
        self.assertEqual(confirmed.state["mode"], "POST_SALE")
        self.assertEqual(confirmed.state["stage"], "POST_SALE")
        sale = self.conn.execute(
            "SELECT * FROM sales WHERE id = ?", (confirmed.sale_id,)
        ).fetchone()
        self.assertEqual(sale["product_id"], 1)
        self.assertEqual(sale["quantity"], 1)
        self.assertEqual(sale["delivery_zone"], "Playa")
        self.assertEqual(sale["deal_id"], deal_id)
        self.assertEqual(sale["status"], "PENDING_DISPATCH")
        deal = self.conn.execute(
            "SELECT * FROM deals WHERE id = ?", (deal_id,)
        ).fetchone()
        self.assertEqual(deal["status"], "WON")
        types = [
            event["type"]
            for event in events.list_events(self.conn, self.conversation["id"])
        ]
        self.assertIn("sale_created", types)
        self.assertIn("offer_cleared", types)
        self.assertEqual(len(outbox.list_outbox(self.conn)), 3)

    def test_duplicate_confirmation_does_not_create_a_second_sale(self):
        self._run("turn-1", "Quiero la laptop")
        self._run(
            "turn-2",
            "Me llamo Ana Prueba, zona Playa, Calle 1 #2, mi teléfono es 55500001",
        )
        first = self._run("turn-3", "Sí, dale")
        second = self._run("turn-3", "Sí, dale")
        self.assertTrue(second.duplicate)
        self.assertEqual(
            self.conn.execute("SELECT COUNT(*) FROM sales").fetchone()[0], 1
        )
        self.assertEqual(first.sale_id is not None, True)

    def test_missing_data_keeps_asking_and_does_not_create_a_sale(self):
        self._run("turn-1", "Quiero la laptop")
        result = self._run("turn-2", "Sí, dale")
        self.assertEqual(result.decision.move.value, "ASK_DATA")
        self.assertIsNone(result.sale_id)
        self.assertEqual(
            self.conn.execute("SELECT COUNT(*) FROM sales").fetchone()[0], 0
        )

    def test_eval_runner_observes_sale_status_and_zone(self):
        scenario = Scenario.model_validate(
            {
                "id": "sale-flow-runner",
                "version": 1,
                "schema_version": 1,
                "tags": ["closing"],
                "setup": {
                    "product": "Laptop Ultraligera",
                    "stock": 3,
                    "zone": "Playa",
                    "customer": {"name": "Ana Prueba"},
                },
                "turns": [
                    {"from": "customer", "text": "Quiero la laptop"},
                    {
                        "from": "customer",
                        "text": "Me llamo Ana Prueba, zona Playa, Calle 1 #2, "
                        "mi teléfono es 55500001",
                    },
                    {"from": "customer", "text": "Sí, dale"},
                ],
                "expect": {
                    "sale_created": True,
                    "sale_status": "PENDING_DISPATCH",
                    "sale_zone": "Playa",
                    "tools": ["sales.create_sale"],
                },
            }
        )

        def factory(conn, conversation, _text):
            async def understand(_context, text):
                return self._understand(text)

            async def compose(_context, _understanding, decision, _tools):
                return await self._compose(_context, _understanding, decision, _tools)

            return (
                understand,
                adapters.build_tools(conn, conversation),
                compose,
            )

        run = eval_runner.run_scenario(
            self.conn, scenario, adapters_factory=factory
        )
        statuses = {check.name: check.status for check in run.checks}
        self.assertEqual(statuses["sale_created"], "pass")
        self.assertEqual(statuses["sale_status"], "pass")
        self.assertEqual(statuses["sale_zone"], "pass")
        self.assertEqual(statuses["tools"], "pass")

    def test_stock_failure_returns_a_safe_reply_without_a_sale(self):
        self._run("turn-1", "Quiero 4 laptops")
        self._run(
            "turn-2",
            "Me llamo Ana Prueba, zona Playa, Calle 1 #2, mi teléfono es 55500001",
        )
        result = self._run("turn-3", "Sí, dale")
        self.assertEqual(result.decision.move.value, "HANDOFF")
        self.assertEqual(result.sale_error, "stock")
        self.assertIn("unidades suficientes", result.reply)
        self.assertIsNone(result.sale_id)
        self.assertIsNotNone(result.state["pending_offer"])
        self.assertEqual(
            self.conn.execute("SELECT COUNT(*) FROM sales").fetchone()[0], 0
        )

    def test_coverage_failure_returns_a_safe_reply_without_a_sale(self):
        self.conn.execute("DELETE FROM supplier_delivery_zones")
        self.conn.commit()
        self._run("turn-1", "Quiero la laptop")
        self._run(
            "turn-2",
            "Me llamo Ana Prueba, zona Playa, Calle 1 #2, mi teléfono es 55500001",
        )
        result = self._run("turn-3", "Sí, dale")
        self.assertEqual(result.decision.move.value, "HANDOFF")
        self.assertEqual(result.sale_error, "coverage")
        self.assertIn("no tiene entrega confirmada", result.reply)
        self.assertIsNone(result.sale_id)
        self.assertEqual(
            self.conn.execute("SELECT COUNT(*) FROM sales").fetchone()[0], 0
        )

    def test_rejection_clears_the_offer_and_loses_the_deal(self):
        offered = self._run("turn-1", "Quiero la laptop")
        deal_id = offered.state["deal_id"]
        result = self._run("turn-2", "No, gracias")
        self.assertEqual(result.decision.move.value, "RESPECT_REJECTION")
        self.assertIsNone(result.state["pending_offer"])
        deal = self.conn.execute(
            "SELECT * FROM deals WHERE id = ?", (deal_id,)
        ).fetchone()
        self.assertEqual(deal["status"], "LOST")
        self.assertEqual(
            self.conn.execute("SELECT COUNT(*) FROM sales").fetchone()[0], 0
        )
