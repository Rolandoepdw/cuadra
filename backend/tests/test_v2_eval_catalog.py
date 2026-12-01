"""Contract tests for the v2 reusable evaluation catalog."""

import json
import tempfile
import unittest
from pathlib import Path

from cuadra.agent.evaluation import CATALOG_DIR, load_scenarios


class V2EvalCatalogTests(unittest.TestCase):
    def test_default_catalog_has_unique_valid_scenarios(self):
        scenarios = load_scenarios(CATALOG_DIR)
        self.assertGreaterEqual(len(scenarios), 8)
        ids = [scenario.id for scenario in scenarios]
        self.assertEqual(len(ids), len(set(ids)))
        for scenario in scenarios:
            self.assertEqual(scenario.schema_version, 1)
            self.assertTrue(scenario.tags)
            self.assertTrue(scenario.turns)
            self.assertTrue(scenario.expect)

    def test_catalog_covers_the_initial_families(self):
        tags = {tag for scenario in load_scenarios(CATALOG_DIR) for tag in scenario.tags}
        required = {
            "closing",
            "objection",
            "stock",
            "rejection",
            "escalation",
            "model",
            "identity",
        }
        self.assertTrue(required <= tags, required - tags)

    def test_duplicate_id_is_rejected(self):
        scenario = {
            "id": "duplicate-case",
            "version": 1,
            "schema_version": 1,
            "tags": ["closing"],
            "setup": {},
            "turns": [{"from": "customer", "text": "hola"}],
            "expect": {"sale_created": False},
        }
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "duplicates.jsonl"
            line = json.dumps(scenario)
            path.write_text(f"{line}\n{line}\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "duplicate scenario id"):
                load_scenarios(path)

    def test_invalid_line_reports_file_and_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bad.jsonl"
            path.write_text("{not-json}\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, r"bad\.jsonl:1"):
                load_scenarios(path)
