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

from cuadra import config, db, main
from cuadra.channels import telegram_user
from cuadra.domain import conversations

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
