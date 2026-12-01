"""V2 deals: lifecycle and the link to the authoritative sales table."""

import tempfile
import unittest
from pathlib import Path

from cuadra import config, db
from cuadra.domain import deals, sales
from cuadra.domain.errors import Invalid


class V2DealsTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._old_db = config.DB_PATH
        config.DB_PATH = Path(self._tmp.name) / "test.db"
        self.conn = db.connect()
        db.apply_migrations(self.conn)
        self.conn.execute("INSERT INTO categories (id, name) VALUES (1, 'Tech')")
        self.conn.execute(
            """INSERT INTO suppliers (id, name, telegram_id, delivery_zone)
               VALUES (1, 'TCP Uno', '111222333', 'La Habana')"""
        )
        self.conn.execute(
            "INSERT INTO zones (id, name, active) VALUES (1, 'Playa', 1)"
        )
        self.conn.execute(
            "INSERT INTO supplier_delivery_zones (supplier_id, zone_id) VALUES (1, 1)"
        )
        self.conn.execute(
            """INSERT INTO products
               (id, supplier_id, category_id, name, description, price, currency,
                commission, commission_currency, commission_type, stock, status,
                specifications_json)
               VALUES (1, 1, 1, 'Laptop', 'Demo', 100, 'USD', 10, 'USD',
                       'FIXED', 5, 'ACTIVE', '{}')"""
        )
        self.conn.execute(
            "INSERT INTO customers (id, name, preferences_json) VALUES (1, 'Cliente', '{}')"
        )
        self.conn.execute(
            """INSERT INTO conversations (id, customer_id, channel, status)
               VALUES (1, 1, 'telegram', 'ACTIVE')"""
        )
        self.conn.commit()

    def tearDown(self):
        self.conn.close()
        config.DB_PATH = self._old_db
        self._tmp.cleanup()

    def _deal(self, **overrides):
        params = {
            "customer_id": 1,
            "product_id": 1,
            "quantity": 1,
            "channel_focus": "telegram",
            "context": {"source": "test"},
        }
        params.update(overrides)
        return deals.create_deal(self.conn, **params)

    def _sale(self):
        return sales.create_sale(
            self.conn,
            conversation_id=1,
            customer_id=1,
            product_id=1,
            quantity=1,
            recipient_name="Cliente",
            delivery_zone="Playa",
            delivery_address="Calle 1 #2",
            customer_phone="55500001",
            mode="autonomous",
        )

    def test_create_and_find_active_deal(self):
        deal = self._deal()
        self.assertEqual(deal["status"], "OPEN")
        self.assertEqual(deal["stage"], "DISCOVERY")
        self.assertEqual(deal["context"], {"source": "test"})
        self.assertEqual(deals.find_active_deal(self.conn, 1, 1)["id"], deal["id"])

    def test_won_is_terminal_and_invalid_transition_raises(self):
        deal = self._deal()
        won = deals.transition(self.conn, deal["id"], "WON", stage="POST_SALE")
        self.assertEqual(won["status"], "WON")
        self.assertEqual(won["stage"], "POST_SALE")
        with self.assertRaises(Invalid):
            deals.transition(self.conn, deal["id"], "OPEN")

    def test_attach_sale_links_both_sides_and_wins_deal(self):
        deal = self._deal()
        sale = self._sale()
        linked = deals.attach_sale(self.conn, deal["id"], sale["id"])
        self.assertEqual(linked["status"], "WON")
        self.assertEqual(linked["stage"], "POST_SALE")
        self.assertEqual(sales.get_sale(self.conn, sale["id"])["deal_id"], deal["id"])

    def test_attach_rejects_a_sale_from_another_customer(self):
        deal = self._deal()
        self.conn.execute(
            "INSERT INTO customers (id, name, preferences_json) VALUES (2, 'Otro', '{}')"
        )
        self.conn.commit()
        sale = sales.create_sale(
            self.conn,
            conversation_id=None,
            customer_id=2,
            product_id=1,
            quantity=1,
            recipient_name="Otro",
            delivery_zone="Playa",
            delivery_address="Calle 2",
            customer_phone="55500002",
            mode="autonomous",
        )
        with self.assertRaises(Invalid):
            deals.attach_sale(self.conn, deal["id"], sale["id"])

    def test_deal_columns_are_present_on_sales_and_escalations(self):
        for table in ("sales", "escalations"):
            columns = {
                row[1] for row in self.conn.execute(f"PRAGMA table_info({table})")
            }
            self.assertIn("deal_id", columns)
