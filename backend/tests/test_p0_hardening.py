"""P0 hardening: media exposure, dashboard base, start script PIN and seed reset.

Throwaway SQLite database, no model server, no network. Run from `backend/`:

    .venv\\Scripts\\python.exe -m unittest tests.test_p0_hardening -v
"""

import asyncio
import importlib.util
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from fastapi.routing import Mount
from fastapi.testclient import TestClient

from cuadra import channels, config, db, main
from cuadra.ai import handlers, llm, llm_profiles
from cuadra.channels import telegram_user
from cuadra.domain import broadcasts as broadcasts_domain, conversations

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"


def load_script(name: str):
    path = BACKEND / "scripts" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"{name}_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class MediaExposureTests(unittest.TestCase):
    """A-01: /media must serve product photos only."""

    def test_only_the_photos_subtree_is_mounted(self):
        mounts = [
            route
            for route in main.app.routes
            if isinstance(route, Mount) and route.path.startswith("/media")
        ]
        self.assertEqual([mount.path for mount in mounts], ["/media/fotos"])
        self.assertEqual(
            Path(mounts[0].app.directory).resolve(),
            (config.DATA_DIR / "fotos").resolve(),
        )

    def test_data_files_are_not_public(self):
        client = TestClient(main.app)
        for path in (
            "/media/cuadra.db",
            "/media/telegram_user.session",
            "/media/logs/cuadra.log",
            "/media/backups/cuadra.db",
        ):
            response = client.get(path)
            self.assertEqual(response.status_code, 404, path)


class DashboardBaseTests(unittest.TestCase):
    """E-02: deep links must resolve /assets, not /customers/assets."""

    def test_vite_uses_an_absolute_base(self):
        text = (ROOT / "dashboard" / "vite.config.ts").read_text(
            encoding="utf-8"
        )
        self.assertIn('base: "/"', text)
        self.assertNotIn('base: "./"', text)


class StartScriptPinTests(unittest.TestCase):
    """A-04: readiness probes use the configured PIN, not a hard-coded 0000."""

    def test_the_script_reads_cuadra_pin(self):
        text = (ROOT / "start_cuadra.ps1").read_text(encoding="utf-8")
        self.assertIn("CUADRA_PIN", text)
        self.assertIn("$pinHeader", text)
        self.assertNotIn('"X-PIN" = "0000"', text)


class SeedResetTests(unittest.TestCase):
    """H-03: --reset must work when the fixture already has turns."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._old_db_path = config.DB_PATH
        config.DB_PATH = Path(self._tmp.name) / "test.db"
        conn = db.connect()
        try:
            db.apply_migrations(conn)
        finally:
            conn.close()
        self.seed = load_script("seed_l3_eval")

    def tearDown(self):
        config.DB_PATH = self._old_db_path
        self._tmp.cleanup()

    def test_reset_deletes_turns_before_the_conversation(self):
        conn = db.connect()
        try:
            customer = conversations.get_or_create_customer(
                conn, "telegram", "eval-reset-test"
            )
            conversation = conversations.get_or_create_open_conversation(
                conn, customer["id"], "telegram", identity="userbot"
            )
            conn.execute(
                """INSERT INTO turns (conversation_id, status, due_at)
                   VALUES (?, 'OPEN', datetime('now'))""",
                (conversation["id"],),
            )
            conn.commit()

            with patch("builtins.print"):
                self.seed._reset(conn)

            for table in ("turns", "conversations", "customer_channels", "customers"):
                count = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                self.assertEqual(count, 0, table)
        finally:
            conn.close()


class TransientRpcTests(unittest.TestCase):
    """D-06: 5xx/timeouts from Telegram are retried, not marked FAILED."""

    def test_server_errors_are_transient(self):
        from telethon.errors import RPCError, ServerError, TimedOutError

        for exc in (
            ServerError(None, "INTERNAL"),
            TimedOutError(None, "Timeout"),
            RPCError(None, "INTERNAL", code=500),
        ):
            mapped = telegram_user._map_error(exc)
            self.assertIsInstance(mapped, TimeoutError, type(exc).__name__)

    def test_client_errors_stay_permanent(self):
        from telethon.errors import ChannelPrivateError

        mapped = telegram_user._map_error(ChannelPrivateError(None))
        self.assertNotIsInstance(mapped, TimeoutError)


class ManualBroadcastCategoryTests(unittest.TestCase):
    """B-03: manual group picks still obey the category rule."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._old_db_path = config.DB_PATH
        config.DB_PATH = Path(self._tmp.name) / "test.db"
        conn = db.connect()
        try:
            db.apply_migrations(conn)
            conn.executemany(
                "INSERT INTO categories (id, name) VALUES (?, ?)",
                [(1, "Accesorios"), (2, "Audio")],
            )
            conn.execute(
                "INSERT INTO suppliers (id, name) VALUES (1, 'TCP')"
            )
            conn.execute(
                """INSERT INTO products
                   (id, supplier_id, category_id, name, price, commission)
                   VALUES (1, 1, 1, 'Mouse', 10, 1)"""
            )
            conn.executemany(
                """INSERT INTO broadcast_groups
                   (id, channel, target, name, status, sender)
                   VALUES (?, 'telegram', ?, ?, 'ACTIVE', 'userbot')""",
                [(1, "@acc", "Accesorios"), (2, "@audio", "Audio")],
            )
            conn.executemany(
                "INSERT INTO group_categories (group_id, category_id) VALUES (?, ?)",
                [(1, 1), (2, 2)],
            )
            conn.execute(
                """INSERT INTO broadcasts (id, channel, template, product_id)
                   VALUES (1, 'telegram', 'hola', 1)"""
            )
            conn.executemany(
                "INSERT INTO broadcast_group_links (broadcast_id, group_id) VALUES (1, ?)",
                [(1,), (2,)],
            )
            conn.commit()
        finally:
            conn.close()

    def tearDown(self):
        config.DB_PATH = self._old_db_path
        self._tmp.cleanup()

    def test_manual_targets_exclude_a_group_for_another_category(self):
        conn = db.connect()
        try:
            broadcast = broadcasts_domain.get_broadcast(conn, 1)
            groups = broadcasts_domain.eligible_groups(conn, broadcast)
        finally:
            conn.close()
        self.assertEqual([group["id"] for group in groups], [1])


class LlmProviderHeadersTests(unittest.TestCase):
    """OpenCode Go rejects requests without a session header."""

    def test_go_headers_include_session_and_auth(self):
        old_url, old_key, old_session = (
            config.LLM_BASE_URL,
            config.LLM_API_KEY,
            config.LLM_SESSION_ID,
        )
        config.LLM_BASE_URL = "https://opencode.ai/inference/go/openai/v1"
        config.LLM_API_KEY = "test-key"
        config.LLM_SESSION_ID = "test-session"
        try:
            profile = llm_profiles.LlmProfile(
                "remote", "openai", config.LLM_BASE_URL, config.LLM_API_KEY,
                config.LLM_MODEL, False,
            )
            headers = llm._headers(profile)
        finally:
            config.LLM_BASE_URL, config.LLM_API_KEY, config.LLM_SESSION_ID = (
                old_url,
                old_key,
                old_session,
            )
        self.assertEqual(headers["Authorization"], "Bearer test-key")
        self.assertEqual(headers["x-opencode-session"], "test-session")
        self.assertEqual(headers["User-Agent"], "cuadra-core/1.0")

    def test_local_headers_do_not_send_the_go_session(self):
        old_url, old_key = config.LLM_BASE_URL, config.LLM_API_KEY
        config.LLM_BASE_URL = "http://127.0.0.1:8080/v1"
        config.LLM_API_KEY = ""
        try:
            profile = llm_profiles.LlmProfile(
                "remote", "openai", config.LLM_BASE_URL, config.LLM_API_KEY,
                config.LLM_MODEL, False,
            )
            headers = llm._headers(profile)
        finally:
            config.LLM_BASE_URL, config.LLM_API_KEY = old_url, old_key
        self.assertEqual(headers, {})


class DashboardApiContractTests(unittest.TestCase):
    """A-05/A-12: the documented query names and bounds are enforced."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._old_db_path = config.DB_PATH
        self._old_debug = config.DEBUG
        config.DB_PATH = Path(self._tmp.name) / "test.db"
        config.DEBUG = True
        conn = db.connect()
        try:
            db.apply_migrations(conn)
            conn.executemany(
                """INSERT INTO broadcast_groups
                   (id, channel, target, name, status, sender)
                   VALUES (?, 'telegram', ?, ?, ?, 'userbot')""",
                [
                    (1, "@a", "Activo", "ACTIVE"),
                    (2, "@b", "Pausado", "PAUSED"),
                ],
            )
            conn.commit()
        finally:
            conn.close()
        self.client = TestClient(main.app)
        self.headers = {"X-PIN": config.PIN or ""}

    def tearDown(self):
        config.DB_PATH = self._old_db_path
        config.DEBUG = self._old_debug
        self._tmp.cleanup()

    def test_status_filter_is_not_silently_ignored(self):
        response = self.client.get(
            "/api/broadcast-groups?status=PAUSED", headers=self.headers
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual([row["id"] for row in response.json()], [2])

    def test_debug_escalations_bounds_limit_and_offset(self):
        for query in ("limit=0", "limit=501", "offset=-1"):
            response = self.client.get(
                f"/api/debug/escalations?{query}", headers=self.headers
            )
            self.assertEqual(response.status_code, 422, query)


class BroadcastIdempotencyTests(unittest.TestCase):
    """D-07: a crash after the send must not publish the post twice."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._old_db_path = config.DB_PATH
        config.DB_PATH = Path(self._tmp.name) / "test.db"
        conn = db.connect()
        try:
            db.apply_migrations(conn)
            conn.execute(
                """INSERT INTO broadcast_groups
                   (id, channel, target, name, status, sender)
                   VALUES (1, 'telegram', '@grupo', 'Grupo', 'ACTIVE', 'userbot')"""
            )
            conn.execute(
                """INSERT INTO broadcasts (id, channel, template, status)
                   VALUES (1, 'telegram', 'hola', 'SCHEDULED')"""
            )
            conn.execute(
                """INSERT INTO broadcast_posts
                   (id, broadcast_id, group_id, channel, sent_text, status,
                    attempts, window_start)
                   VALUES (1, 1, 1, 'telegram', 'hola', 'QUEUED', 0,
                           '2026-11-29')"""
            )
            conn.commit()
        finally:
            conn.close()

    def tearDown(self):
        config.DB_PATH = self._old_db_path
        self._tmp.cleanup()

    def test_a_requeued_post_skips_the_part_already_sent(self):
        calls = []

        class FakeSender:
            async def send_text(self, target, text):
                calls.append((target, text))
                return "42"

        payload = {
            "post_id": 1,
            "broadcast_id": 1,
            "group_id": 1,
        }
        with patch.object(channels, "get_sender", return_value=FakeSender()), patch.object(
            handlers, "_check_token_bucket", new=AsyncMock()
        ):
            asyncio.run(handlers.send_broadcast(payload))
            self.assertEqual(len(calls), 1)

            # Simulate a crash between the network call and record_result.
            conn = db.connect()
            try:
                conn.execute(
                    "UPDATE broadcast_posts SET status = 'QUEUED' WHERE id = 1"
                )
                conn.commit()
            finally:
                conn.close()

            asyncio.run(handlers.send_broadcast(payload))

        self.assertEqual(len(calls), 1, "the text part was sent twice")


class FloodWaitFallbackTests(unittest.TestCase):
    """D-01: a FloodWait on the Markdown send must not be retried as plain."""

    def test_flood_wait_is_not_retried(self):
        from telethon.errors import FloodWaitError

        calls = []

        class FakeClient:
            async def send_message(self, entity, text, **kwargs):
                calls.append(kwargs)
                raise FloodWaitError(request=None, capture=60)

        client = FakeClient()
        with patch.object(
            telegram_user, "_require_client", return_value=client
        ), patch.object(telegram_user, "_guard_account"), patch.object(
            telegram_user,
            "_resolve",
            new=AsyncMock(return_value=SimpleNamespace(id=1)),
        ), patch.object(
            telegram_user,
            "_map_or_cool_down",
            side_effect=lambda exc: exc,
        ) as mapped, patch.object(
            telegram_user.rate_limit, "mark_action"
        ):
            with self.assertRaises(FloodWaitError):
                asyncio.run(telegram_user.send_text("1", "```tabla```"))

        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0].get("parse_mode"), "markdown")
        mapped.assert_called_once()


if __name__ == "__main__":
    unittest.main()
