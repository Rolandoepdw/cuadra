"""Provider/model catalog for the standard v1 model selector."""

import tempfile
import unittest
from pathlib import Path

from cuadra import config, db
from cuadra.ai import llm_catalog, llm_profiles
from cuadra.domain import settings


class LlmCatalogTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._old = {
            "DB_PATH": config.DB_PATH,
            "LLM_MODELS_DIR": config.LLM_MODELS_DIR,
            "LLM_MODEL_PATH": config.LLM_MODEL_PATH,
            "LLM_LOCAL_MODEL": config.LLM_LOCAL_MODEL,
            "LLM_LOCAL_BASE_URL": config.LLM_LOCAL_BASE_URL,
            "LLM_BASE_URL": config.LLM_BASE_URL,
            "LLM_MODEL": config.LLM_MODEL,
            "LLM_API_KEY": config.LLM_API_KEY,
            "LLM_PROVIDER": config.LLM_PROVIDER,
            "LLM_MANAGE": config.LLM_MANAGE,
            "LLM_MODE_ENV": config.LLM_MODE_ENV,
            "LLM_MODE_DEFAULT": config.LLM_MODE_DEFAULT,
        }
        config.DB_PATH = Path(self._tmp.name) / "test.db"
        models = Path(self._tmp.name) / "models"
        models.mkdir()
        (models / "local-a.gguf").write_bytes(b"GGUF")
        (models / "local-b.gguf").write_bytes(b"GGUF")
        config.LLM_MODELS_DIR = models
        config.LLM_MODEL_PATH = ""
        config.LLM_LOCAL_MODEL = "local-a.gguf"
        config.LLM_LOCAL_BASE_URL = "http://127.0.0.1:18080/v1"
        config.LLM_BASE_URL = "https://remote.example/v1"
        config.LLM_MODEL = "remote-a"
        config.LLM_API_KEY = "env-secret"
        config.LLM_PROVIDER = "openai"
        config.LLM_MANAGE = True
        config.LLM_MODE_ENV = ""
        config.LLM_MODE_DEFAULT = "remote"

        conn = db.connect()
        try:
            db.apply_migrations(conn)
            conn.execute("DELETE FROM settings")
            conn.commit()
        finally:
            conn.close()

    def tearDown(self):
        for name, value in self._old.items():
            setattr(config, name, value)
        self._tmp.cleanup()

    def _conn(self):
        return db.connect()

    def test_defaults_create_local_and_legacy_remote_and_pick_remote(self):
        conn = self._conn()
        try:
            active = llm_catalog.ensure_defaults(conn)
            data = llm_catalog.list_providers(conn)
        finally:
            conn.close()
        kinds = {provider["kind"] for provider in data["providers"]}
        self.assertEqual(kinds, {"local", "openai"})
        self.assertEqual(active["provider_kind"], "openai")
        self.assertEqual(data["active_model_id"], active["model_db_id"])
        self.assertNotIn("api_key", data["providers"][0])
        self.assertTrue(any(p["api_key_set"] for p in data["providers"]))

    def test_legacy_local_mode_preserves_local_active(self):
        conn = self._conn()
        try:
            settings.set(conn, settings.LLM_MODE_KEY, "local")
            active = llm_catalog.ensure_defaults(conn)
        finally:
            conn.close()
        self.assertEqual(active["provider_kind"], "local")
        self.assertEqual(active["model_id"], "local-a.gguf")

    def test_forced_local_mode_wins_over_persisted_remote(self):
        conn = self._conn()
        try:
            llm_catalog.ensure_defaults(conn)
            config.LLM_MODE_ENV = "local"
            active = llm_catalog.ensure_defaults(conn)
        finally:
            conn.close()
        self.assertEqual(active["provider_kind"], "local")

    def test_provider_models_visibility_and_selection(self):
        conn = self._conn()
        try:
            llm_catalog.ensure_defaults(conn)
            provider = llm_catalog.create_provider(
                conn,
                name="OpenRouter",
                kind="openai",
                base_url="https://openrouter.ai/api/v1",
                api_key="secret",
            )
            rows = llm_catalog.replace_provider_models(
                conn, provider["id"], ["model-z", "model-y"]
            )
            self.assertEqual([r["model_id"] for r in rows], ["model-y", "model-z"])
            target = next(r for r in rows if r["model_id"] == "model-z")
            hidden = llm_catalog.set_model_visible(conn, target["id"], False)
            self.assertEqual(hidden["visible"], 0)
            with self.assertRaises(ValueError):
                llm_catalog.set_active_model(conn, target["id"])
            active = llm_catalog.set_active_model(
                conn, next(r["id"] for r in rows if r["model_id"] == "model-y")
            )
            self.assertEqual(active["provider_name"], "OpenRouter")
            with self.assertRaises(ValueError):
                llm_catalog.set_model_visible(conn, active["model_db_id"], False)
        finally:
            conn.close()

    def test_local_sync_marks_missing_models_unavailable(self):
        conn = self._conn()
        try:
            llm_catalog.ensure_defaults(conn)
            local = next(p for p in llm_catalog.list_providers(conn)["providers"] if p["kind"] == "local")
            (config.LLM_MODELS_DIR / "local-b.gguf").unlink()
            rows = llm_catalog.sync_local_models(conn, local["id"])
            by_name = {row["model_id"]: row for row in rows}
            self.assertEqual(by_name["local-b.gguf"]["available"], 0)
            self.assertEqual(by_name["local-a.gguf"]["available"], 1)
        finally:
            conn.close()

    def test_profile_uses_catalog_provider_credentials(self):
        conn = self._conn()
        try:
            llm_catalog.ensure_defaults(conn)
            provider = llm_catalog.create_provider(
                conn,
                name="Groq",
                kind="openai",
                base_url="https://api.groq.com/openai/v1/",
                api_key="groq-secret",
            )
            rows = llm_catalog.replace_provider_models(conn, provider["id"], ["groq-model"])
            llm_catalog.set_active_model(conn, rows[0]["id"])
            profile = llm_profiles.profile()
        finally:
            conn.close()
        self.assertEqual(profile.mode, "remote")
        self.assertEqual(profile.base_url, "https://api.groq.com/openai/v1")
        self.assertEqual(profile.api_key, "groq-secret")
        self.assertEqual(profile.model, "groq-model")
