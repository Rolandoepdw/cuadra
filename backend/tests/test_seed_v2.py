"""V2 seed: realistic catalog, idempotency and reset preserving model config."""

import importlib.util
import tempfile
import unittest
from pathlib import Path

from cuadra import config, db
from cuadra.domain import conversations, settings

BACKEND = Path(__file__).resolve().parents[1]


def load_seed_script():
    path = BACKEND / "scripts" / "seed_v2.py"
    spec = importlib.util.spec_from_file_location("seed_v2_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class V2SeedTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._old_db = config.DB_PATH
        config.DB_PATH = Path(self._tmp.name) / "seed.db"
        self.conn = db.connect()
        db.apply_migrations(self.conn)
        self.seed_v2 = load_seed_script()
        self.catalog = self.seed_v2._load(self.seed_v2.CATALOG_PATH)
        self.secrets = self.seed_v2._load(self.seed_v2.SECRETS_PATH)

    def tearDown(self):
        self.conn.close()
        config.DB_PATH = self._old_db
        self._tmp.cleanup()

    def _count(self, table: str) -> int:
        return self.conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]

    def test_seed_is_realistic_and_idempotent(self):
        manifest = self.seed_v2.seed(self.conn, self.catalog, self.secrets)
        self.seed_v2.seed(self.conn, self.catalog, self.secrets)
        self.assertEqual(manifest["zones"], 8)
        self.assertEqual(manifest["categories"], 5)
        self.assertEqual(manifest["products"], 25)
        self.assertEqual(self._count("suppliers"), 1)
        self.assertEqual(self._count("products"), 25)
        self.assertEqual(
            self.conn.execute(
                "SELECT COUNT(*) FROM product_categories WHERE is_primary = 1"
            ).fetchone()[0],
            25,
        )
        supplier = self.conn.execute("SELECT * FROM suppliers").fetchone()
        self.assertEqual(supplier["name"], "Rolando")
        self.assertEqual(supplier["business_alias"], "@rolandopl")
        self.assertEqual(supplier["telegram_id"], "@rolandopl")
        self.assertEqual(
            self.conn.execute(
                "SELECT COUNT(*) FROM supplier_delivery_zones WHERE supplier_id = ?",
                (supplier["id"],),
            ).fetchone()[0],
            8,
        )
        statuses = {
            row["status"]: row["n"]
            for row in self.conn.execute(
                "SELECT status, COUNT(*) AS n FROM products GROUP BY status"
            )
        }
        self.assertEqual(statuses["OUT_OF_STOCK"], 3)
        self.assertEqual(statuses["PAUSED"], 1)
        self.assertEqual(statuses["ACTIVE"], 21)

    def test_conversation_reset_on_an_empty_catalog_seeds_it(self):
        customer = conversations.get_or_create_customer(
            self.conn, "telegram", "empty-catalog", "Cliente Vacío"
        )
        conversation = conversations.get_or_create_open_conversation(
            self.conn, int(customer["id"]), "telegram", identity="userbot"
        )
        conversations.add_message(
            self.conn,
            int(conversation["id"]),
            "INBOUND",
            "customer",
            body="Hola",
        )
        self.assertEqual(self._count("products"), 0)
        manifest = self.seed_v2.reset_conversations(
            self.conn, self.catalog, self.secrets
        )
        self.assertEqual(manifest["products"], 25)
        self.assertEqual(self._count("suppliers"), 1)
        self.assertEqual(self._count("zones"), 8)
        self.assertEqual(self._count("customers"), 0)
        self.assertEqual(self._count("conversations"), 0)

    def test_conversation_reset_preserves_the_catalog_and_models(self):
        self.seed_v2.seed(self.conn, self.catalog, self.secrets)
        self.conn.execute(
            """INSERT INTO llm_providers
               (id, name, kind, base_url, api_key, enabled)
               VALUES (1, 'Test provider', 'openai', 'http://test/v1', 'secret', 1)"""
        )
        self.conn.execute(
            """INSERT INTO llm_models
               (id, provider_id, model_id, display_name, visible, available)
               VALUES (1, 1, 'test-model', 'test-model', 1, 1)"""
        )
        self.conn.commit()
        settings.set(self.conn, settings.LLM_ACTIVE_MODEL_KEY, "1")
        customer = conversations.get_or_create_customer(
            self.conn, "telegram", "conversation-reset", "Cliente Reset"
        )
        conversation = conversations.get_or_create_open_conversation(
            self.conn, int(customer["id"]), "telegram", identity="userbot"
        )
        conversations.add_message(
            self.conn,
            int(conversation["id"]),
            "INBOUND",
            "customer",
            body="Hola",
        )

        cleared = self.seed_v2._clear_conversations(self.conn)
        self.assertIn("conversations", cleared)
        for table in ("customers", "conversations", "messages", "turns"):
            self.assertEqual(self._count(table), 0, table)
        self.assertEqual(self._count("products"), 25)
        self.assertEqual(self._count("suppliers"), 1)
        self.assertEqual(self._count("llm_models"), 1)
        self.assertEqual(
            settings.get(self.conn, settings.LLM_ACTIVE_MODEL_KEY), "1"
        )

    def test_reset_clears_data_but_preserves_models_and_settings(self):
        self.conn.execute(
            """INSERT INTO llm_providers
               (id, name, kind, base_url, api_key, enabled)
               VALUES (1, 'Test provider', 'openai', 'http://test/v1', 'secret', 1)"""
        )
        self.conn.execute(
            """INSERT INTO llm_models
               (id, provider_id, model_id, display_name, visible, available)
               VALUES (1, 1, 'test-model', 'test-model', 1, 1)"""
        )
        self.conn.commit()
        settings.set(self.conn, settings.LLM_ACTIVE_MODEL_KEY, "1")
        self.seed_v2.seed(self.conn, self.catalog, self.secrets)
        self.assertEqual(self._count("products"), 25)

        cleared = self.seed_v2._clear_data(self.conn)
        self.assertGreater(len(cleared), 0)
        self.assertEqual(self._count("products"), 0)
        self.assertEqual(self._count("suppliers"), 0)
        self.assertEqual(self._count("llm_providers"), 1)
        self.assertEqual(self._count("llm_models"), 1)
        self.assertEqual(
            settings.get(self.conn, settings.LLM_ACTIVE_MODEL_KEY), "1"
        )

        self.seed_v2.seed(self.conn, self.catalog, self.secrets)
        self.assertEqual(self._count("products"), 25)
        self.assertEqual(self._count("llm_models"), 1)
