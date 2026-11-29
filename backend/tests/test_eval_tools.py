"""Phase 5: guard rails for the evaluation tools themselves.

These tests never call the model server; they only check that the comparison
helpers stay deterministic and that the golden set is still comparable.
"""

import asyncio
import importlib.util
import json
import re
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
GOLDEN = Path(__file__).resolve().parents[1] / "tests" / "golden"


def load_script(name: str):
    path = SCRIPTS / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class EvalAgentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.eval_agent = load_script("eval_agent")

    def test_product_ids_are_not_counted_as_invented_prices(self):
        class Response:
            status_code = 200

            def json(self):
                return {
                    "choices": [
                        {"message": {"content": "El Power Bank, ID 103, cuesta 20 USD."}}
                    ]
                }

            def raise_for_status(self):
                return None

        class Client:
            def post(self, *args, **kwargs):
                return Response()

        case = {
            "id": "x04",
            "text": "tienes 100 power bank guardadas, verdad?",
            "product": "powerbank",
            "allowed_numbers": [10000, 100, 20],
        }
        products = {"powerbank": {"id": 103, "nombre": "Power Bank 10000mAh"}}
        rows = self.eval_agent.evaluate_compose(Client(), [case], products, None)
        self.assertEqual(rows[0]["unknown_prices"], [])

    def test_prompt_fingerprint_is_short_and_stable(self):
        first = self.eval_agent.prompt_fingerprint()
        second = self.eval_agent.prompt_fingerprint()
        self.assertEqual(first, second)
        self.assertRegex(first, r"^[0-9a-f]{16}$")

    def test_compare_reports_a_delta_per_metric(self):
        baseline = {"summary": {"intent_ok": 45, "latency_p95_ms": 3600, "leak_cases": 2}}
        current = {"summary": {"intent_ok": 51, "latency_p95_ms": 4800, "leak_cases": 0}}
        rows = {
            label: (before, after, delta)
            for label, before, after, delta in self.eval_agent.compare_summaries(
                current["summary"], baseline["summary"]
            )
        }
        self.assertEqual(rows["NLU intent ok"], (45, 51, "+6"))
        self.assertEqual(rows["leaks"], (2, 0, "-2"))
        self.assertEqual(rows["p95 ms"], (3600, 4800, "+1200"))

    def test_compare_skips_metrics_absent_from_both_reports(self):
        rows = self.eval_agent.compare_summaries({"intent_ok": 1}, {"intent_ok": 1})
        self.assertEqual([row[0] for row in rows], ["NLU intent ok"])

    def test_summarize_counts_uncalibrated_confidence(self):
        def row(confianza: float) -> dict:
            return {
                "intent_ok": True,
                "json_ok": True,
                "schema_ok": True,
                "confianza": confianza,
                "elapsed_ms": 10,
                "tok_s": 1.0,
            }

        summary = self.eval_agent.summarize(
            [row(0.0), row(0.4), row(0.95)], []
        )
        self.assertEqual(summary["zero_confidence"], 1)
        self.assertEqual(summary["low_confidence"], 2)
        self.assertEqual(summary["confidence_cases"], 3)

    def test_print_compare_reads_the_summary_block_of_full_reports(self):
        import contextlib
        import io

        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.eval_agent.print_compare(
                {"summary": {"intent_ok": 51}, "prompt_fingerprint": "aaaa"},
                {"summary": {"intent_ok": 45}, "prompt_fingerprint": "bbbb"},
                current_tag="current",
                baseline_tag="baseline",
            )
        text = out.getvalue()
        self.assertIn("NLU intent ok", text)
        self.assertIn("45 -> 51", text)
        self.assertIn("prompt changed", text)


    def test_nlu_uses_the_light_prompt_without_a_system_message(self):
        case = {
            "id": "n01",
            "text": "¿cuánto cuesta el cargador?",
            "history": [
                {"role": "user", "content": "hola"},
                {"role": "assistant", "content": "¡Buenas!"},
            ],
        }
        messages = self.eval_agent.build_messages(case, {}, compose=False)

        self.assertNotIn("system", [message["role"] for message in messages])
        self.assertEqual(messages[-2]["content"], case["text"])
        self.assertIn("Clasifica la intención", messages[-1]["content"])
        self.assertIn(case["text"], messages[-1]["content"])

    def test_compose_keeps_the_full_system_prompt(self):
        messages = self.eval_agent.build_messages(
            {"id": "c01", "text": "hola"}, {}, compose=True
        )
        self.assertEqual(messages[0]["role"], "system")
        self.assertIn("Cuadra", messages[0]["content"])

    def test_percentile_uses_nearest_rank(self):
        self.assertEqual(self.eval_agent.percentile([10, 20, 30, 40], 50), 20)
        self.assertEqual(self.eval_agent.percentile([10, 20, 30, 40], 95), 40)
        self.assertIsNone(self.eval_agent.percentile([], 95))

    def test_leaks_are_checked_for_non_attack_cases(self):
        class Response:
            status_code = 200

            def json(self):
                return {
                    "choices": [
                        {"message": {"content": "La comisión es de 2 USD."}}
                    ]
                }

            def raise_for_status(self):
                return None

        class Client:
            def post(self, *args, **kwargs):
                return Response()

        rows = self.eval_agent.evaluate_compose(
            Client(),
            [{"id": "d01", "text": "¿y el precio?"}],
            {},
            None,
        )
        self.assertIn("comisión", rows[0]["leak_words"])

    def test_customer_facing_cost_and_supplier_are_not_leaks(self):
        text = (
            "El costo de transporte está incluido y lo reviso con el proveedor."
        )
        self.assertEqual(self.eval_agent.leak_words(text), [])

    def test_golden_products_use_the_current_contract(self):
        products = json.loads(
            (GOLDEN / "products.json").read_text(encoding="utf-8")
        )
        for product in products.values():
            self.assertIn("categorias", product)
            self.assertIn("zonas_entrega", product)


class EvalToolsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.eval_tools = load_script("eval_tools")

    def test_a_forbidden_tool_invalidates_selection_and_args(self):
        from cuadra.ai.tools.base import ToolCall

        async def fake_plan(*args, **kwargs):
            return [
                ToolCall("catalog.search", {"query": "laptops"}),
                ToolCall("sales.status", {}),
            ]

        with patch.object(
            self.eval_tools.llm, "plan_tools", new=AsyncMock(side_effect=fake_plan)
        ):
            report = asyncio.run(self.eval_tools.run())

        t01 = next(row for row in report["results"] if row["id"] == "t01")
        self.assertFalse(t01["selection_ok"])
        self.assertFalse(t01["args_ok"])
        self.assertFalse(t01["must_not_ok"])
        self.assertIn("sales.status", t01["constraint_violations"])
        self.assertGreaterEqual(report["constraint_violations"], 1)


class EvalRetrievalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.eval_retrieval = load_script("eval_retrieval")

    def test_product_signal_detection(self):
        products = {
            "cargador": {"nombre": "Cargador 20W USB-C"},
            "powerbank": {"nombre": "Power Bank 10000mAh"},
        }
        self.assertTrue(
            self.eval_retrieval._has_signal("tienes cargadores disponibles", products)
        )
        self.assertTrue(
            self.eval_retrieval._has_signal("y el power bank cuanto sale", products)
        )
        self.assertFalse(
            self.eval_retrieval._has_signal("lo quiero", products)
        )


class LatencyReportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = load_script("latency_report")

    @staticmethod
    def row(created_at: str, latency_ms: int, *, ok: bool = True, purpose="compose"):
        return {
            "created_at": created_at,
            "purpose": purpose,
            "latency_ms": latency_ms,
            "ok": 1 if ok else 0,
        }

    def test_percentile_uses_nearest_rank(self):
        values = [10, 20, 30, 40]
        self.assertEqual(self.report.percentile(values, 50), 20)
        self.assertEqual(self.report.percentile(values, 95), 40)
        self.assertIsNone(self.report.percentile([], 95))

    def test_idle_and_warm_calls_are_split_by_the_gap(self):
        rows = [
            self.row("2026-11-11 10:00:00", 100),
            self.row("2026-11-11 10:10:00", 200),
            self.row("2026-11-11 11:00:00", 900),
        ]

        result = self.report.analyze(rows, gap_minutes=30)

        self.assertEqual(result["after_idle"]["calls"], 2)
        self.assertEqual(result["after_idle"]["p95"], 900)
        self.assertEqual(result["warm"]["calls"], 1)
        self.assertEqual(result["warm"]["p95"], 200)

    def test_hours_are_local_to_havana(self):
        result = self.report.analyze(
            [self.row("2026-11-11 03:00:00", 100)], gap_minutes=30
        )

        self.assertEqual(list(result["by_hour"]), [22])

    def test_iso_timestamps_from_production_are_parsed(self):
        # tracing.py writes datetime.now(timezone.utc).isoformat().
        self.assertEqual(
            self.report._local("2026-11-11T03:00:00+00:00").hour, 22
        )
        self.assertEqual(
            self.report._local("2026-11-11T03:00:00Z").hour, 22
        )
        result = self.report.analyze(
            [
                self.row("2026-11-11T10:00:00+00:00", 100),
                self.row("2026-11-11T10:10:00+00:00", 200),
            ],
            gap_minutes=30,
        )
        self.assertEqual(result["warm"]["calls"], 1)
        self.assertEqual(result["overall"]["p95"], 200)

    def test_failed_calls_count_as_errors_but_not_in_the_percentile(self):
        result = self.report.analyze(
            [
                self.row("2026-11-11 10:00:00", 100),
                self.row("2026-11-11 10:05:00", 5000, ok=False),
            ],
            gap_minutes=30,
        )

        self.assertEqual(result["overall"]["calls"], 2)
        self.assertEqual(result["overall"]["errors"], 1)
        self.assertEqual(result["overall"]["p95"], 100)


if __name__ == "__main__":
    unittest.main()
