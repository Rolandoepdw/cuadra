"""Brand/model search fallback for the v2 catalog."""

import tempfile
import unittest
from pathlib import Path

from cuadra import config, db
from cuadra.domain import catalog


class V2SearchFallbackTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._old_db = config.DB_PATH
        config.DB_PATH = Path(self._tmp.name) / "test.db"
        self.conn = db.connect()
        db.apply_migrations(self.conn)
        self.conn.execute(
            """INSERT INTO suppliers (id, name, delivery_zone)
               VALUES (1, 'TCP Uno', 'La Habana')"""
        )
        self.conn.execute("INSERT INTO categories (id, name) VALUES (1, 'Laptops')")
        self.conn.execute("INSERT INTO categories (id, name) VALUES (2, 'Accesorios')")
        self.conn.executemany(
            """INSERT INTO products
               (id, supplier_id, category_id, name, description, price, currency,
                commission, commission_currency, commission_type, stock,
                status, specifications_json)
               VALUES (?, 1, ?, ?, '', ?, 'USD', 1, 'USD', 'FIXED', 3,
                       'ACTIVE', '{}')""",
            [
                (1, 1, "ASUS ZenBook 14 OLED", 980.0),
                (2, 1, "Lenovo ThinkPad E14 Gen 5", 850.0),
                (3, 2, "Teclado mecanico Redragon Kumara K552", 45.0),
            ],
        )
        self.conn.commit()

    def tearDown(self):
        self.conn.close()
        config.DB_PATH = self._old_db
        self._tmp.cleanup()

    def _search(self, query: str):
        return catalog.search_catalog(self.conn, query)

    def test_brand_only_resolves_the_product(self):
        result = self._search("ASUS")
        self.assertEqual([p["id"] for p in result["products"]], [1])

    def test_model_only_resolves_the_product(self):
        result = self._search("ZenBook")
        self.assertEqual([p["id"] for p in result["products"]], [1])

    def test_keyboard_brand_and_model_resolve(self):
        self.assertEqual([p["id"] for p in self._search("Redragon")["products"]], [3])
        self.assertEqual([p["id"] for p in self._search("Kumara")["products"]], [3])

    def test_category_listing_still_returns_the_family(self):
        result = self._search("laptops")
        self.assertEqual(
            sorted(p["id"] for p in result["products"]), [1, 2]
        )
        self.assertEqual(result["match_kind"], "category")

    def test_unknown_brand_does_not_invent_a_product(self):
        result = self._search("Samsung Galaxy S99")
        self.assertEqual(result["products"], [])
