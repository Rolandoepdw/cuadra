"""Remote/local LLM profile switching and its persisted dashboard choice."""

import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from cuadra import config, db
from cuadra.ai import llm, llm_profiles, llm_server
from cuadra.api import routes_llm
from cuadra.domain import settings


class LlmProfilesTests(unittest.TestCase):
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
            "LLM_MANAGE": config.LLM_MANAGE,
        }
        config.DB_PATH = Path(self._tmp.name) / "test.db"
        models = Path(self._tmp.name) / "models"
        models.mkdir()
        (models / "local-test.gguf").write_bytes(b"GGUF")
        config.LLM_MODELS_DIR = models
        config.LLM_MODEL_PATH = ""
        config.LLM_LOCAL_MODEL = "local-test.gguf"
        config.LLM_LOCAL_BASE_URL = "http://127.0.0.1:18080/v1"
        config.LLM_BASE_URL = "https://remote.example/v1"
        config.LLM_MODEL = "remote-test"
        config.LLM_MANAGE = True
        llm_profiles._forced_mode = None
        conn = db.connect()
        try:
            db.apply_migrations(conn)
            conn.execute(
                "DELETE FROM settings WHERE key IN (?, ?, ?, ?, ?, ?, ?)",
                (
                    settings.LLM_MODE_KEY,
                    settings.LLM_MODEL_KEY,
                    settings.LLM_CTX_KEY,
                    settings.LLM_REMOTE_PROVIDER_KEY,
                    settings.LLM_REMOTE_BASE_URL_KEY,
                    settings.LLM_REMOTE_MODEL_KEY,
                    settings.LLM_REMOTE_API_KEY_KEY,
                ),
            )
            conn.commit()
        finally:
            conn.close()

    def tearDown(self):
        for name, value in self._old.items():
            setattr(config, name, value)
        llm_profiles._forced_mode = None
        self._tmp.cleanup()

    def _mode(self) -> str | None:
        conn = db.connect()
        try:
            return settings.get(conn, settings.LLM_MODE_KEY)
        finally:
            conn.close()

    def test_remote_profile_uses_remote_values(self):
        remote = llm_profiles.profile("remote")
        self.assertEqual(remote.mode, "remote")
        self.assertEqual(remote.base_url, "https://remote.example/v1")
        self.assertEqual(remote.model, "remote-test")
        self.assertFalse(remote.managed)

    def test_local_profile_uses_local_model_and_url(self):
        local = llm_profiles.profile("local")
        self.assertEqual(local.mode, "local")
        self.assertEqual(local.base_url, "http://127.0.0.1:18080/v1")
        self.assertEqual(local.model, "local-test.gguf")
        self.assertTrue(local.managed)

    def test_remote_config_overrides_env_and_key_can_be_kept_or_cleared(self):
        conn = db.connect()
        try:
            saved = llm_profiles.save_remote_config(
                conn,
                provider="openai",
                base_url="https://new.example/v1/",
                model="new-model",
                api_key="secret-key",
            )
            self.assertEqual(saved.base_url, "https://new.example/v1")
            self.assertEqual(saved.model, "new-model")
            self.assertEqual(saved.api_key, "secret-key")

            kept = llm_profiles.save_remote_config(
                conn,
                provider="openai",
                base_url="https://new.example/v1",
                model="new-model",
                api_key=None,
            )
            self.assertEqual(kept.api_key, "secret-key")

            cleared = llm_profiles.save_remote_config(
                conn,
                provider="openai",
                base_url="https://new.example/v1",
                model="new-model",
                clear_api_key=True,
            )
            self.assertEqual(cleared.api_key, "")

            fallback = llm_profiles.clear_remote_config(conn)
        finally:
            conn.close()
        self.assertEqual(fallback.base_url, config.LLM_BASE_URL)
        self.assertEqual(fallback.api_key, config.LLM_API_KEY)

        summary = routes_llm._remote_summary(saved)
        self.assertTrue(summary["api_key_set"])
        self.assertNotIn("api_key", summary)

    def test_model_catalog_parser_handles_openai_and_ollama(self):
        self.assertEqual(
            llm._model_names(
                {"data": [{"id": "gpt-4o-mini"}, {"id": "gpt-4o"}]},
                "openai",
            ),
            ["gpt-4o", "gpt-4o-mini"],
        )
        self.assertEqual(
            llm._model_names({"models": [{"name": "llama3.2"}]}, "ollama"),
            ["llama3.2"],
        )

    def test_remote_models_endpoint_returns_catalog(self):
        with patch.object(
            llm, "fetch_models", new=AsyncMock(return_value=["model-a", "model-b"])
        ):
            result = asyncio.run(
                routes_llm.llm_remote_models(
                    routes_llm.RemoteModelsIn(
                        provider="openai",
                        base_url="https://remote.example/v1",
                        api_key="draft-key",
                    )
                )
            )
        self.assertEqual(result["models"], ["model-a", "model-b"])
        self.assertEqual(result["provider"], "openai")

    def test_switch_is_persisted_and_panel_override_wins(self):
        conn = db.connect()
        try:
            llm_profiles.set_active_mode(conn, "local")
        finally:
            conn.close()
        self.assertEqual(self._mode(), "local")
        self.assertEqual(llm_profiles.active_mode(), "local")

        conn = db.connect()
        try:
            llm_profiles.set_active_mode(conn, "remote")
        finally:
            conn.close()
        self.assertEqual(self._mode(), "remote")
        self.assertEqual(llm_profiles.active_mode(), "remote")

    def test_remote_probe_failure_keeps_local_mode(self):
        conn = db.connect()
        try:
            llm_profiles.set_active_mode(conn, "local")
        finally:
            conn.close()
        with (
            patch.object(
                llm,
                "health",
                new=AsyncMock(return_value={"status": "error_401"}),
            ),
            patch.object(llm_server, "stop") as stop,
        ):
            with self.assertRaises(Exception):
                asyncio.run(
                    routes_llm.llm_set_mode(routes_llm.ModeChoice(mode="remote"))
                )
            stop.assert_not_called()
        self.assertEqual(self._mode(), "local")

    def test_mode_endpoint_starts_local_and_stops_on_remote(self):
        with (
            patch.object(
                llm, "health", new=AsyncMock(return_value={"status": "ok"})
            ),
            patch.object(llm_server, "resolve_model", return_value=Path("local-test.gguf")),
            patch.object(llm_server, "start", return_value={"mode": "local"}) as start,
            patch.object(llm_server, "stop", return_value={"mode": "remote"}) as stop,
            patch.object(llm_server, "status", return_value={"mode": "local"}),
        ):
            asyncio.run(
                routes_llm.llm_set_mode(routes_llm.ModeChoice(mode="local"))
            )
            start.assert_called_once_with(wait=False)
            self.assertEqual(self._mode(), "local")

            asyncio.run(
                routes_llm.llm_set_mode(routes_llm.ModeChoice(mode="remote"))
            )
            stop.assert_called_once()
            self.assertEqual(self._mode(), "remote")
