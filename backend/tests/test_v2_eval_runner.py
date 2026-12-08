"""V2 evaluation runner: scenarios run through the real runtime."""

import tempfile
import unittest
from pathlib import Path

from cuadra import config, db
from cuadra.agent import adapters, eval_runner
from cuadra.agent.contracts import Intent, Understanding
from cuadra.agent.evaluation import Scenario
from cuadra.agent.runtime import ToolSnapshot


def scenario(**overrides) -> Scenario:
    data = {
        "id": "runner-case",
        "version": 1,
        "schema_version": 1,
        "tags": ["test"],
        "setup": {"product": "Laptop Ultraligera", "stock": 3},
        "turns": [{"from": "customer", "text": "Hola"}],
        "expect": {"sale_created": False},
    }
    data.update(overrides)
    return Scenario.model_validate(data)


class V2EvalRunnerTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._old_db = config.DB_PATH
        config.DB_PATH = Path(self._tmp.name) / "eval.db"
        self.conn = db.connect()
        db.apply_migrations(self.conn)

    def tearDown(self):
        self.conn.close()
        config.DB_PATH = self._old_db
        self._tmp.cleanup()

    @staticmethod
    def _fake(
        understand_value=None,
        reply="respuesta",
        tools=None,
        compose_error=None,
        understand_error=None,
    ):
        def factory(_conn, _conversation, _text):
            async def understand(_context, _text):
                if understand_error is not None:
                    raise understand_error
                return understand_value or Understanding()

            async def run_tools(_context, _understanding):
                return tools or ToolSnapshot()

            async def compose(_context, _understanding, _decision, _tools):
                if compose_error is not None:
                    raise compose_error
                return reply

            return understand, run_tools, compose

        return factory

    def test_rejection_is_executed_and_unobserved_checks_are_unsupported(self):
        run = eval_runner.run_scenario(
            self.conn,
            scenario(
                expect={
                    "respects_rejection": True,
                    "sale_created": False,
                    "retries_close": False,
                }
            ),
            adapters_factory=self._fake(
                understand_value=Understanding(
                    intent=Intent.REJECTION, rejected=True
                ),
                reply="Entendido, no insisto.",
            ),
        )
        statuses = {check.name: check.status for check in run.checks}
        self.assertEqual(statuses["respects_rejection"], "pass")
        self.assertEqual(statuses["sale_created"], "pass")
        self.assertEqual(statuses["retries_close"], "unsupported")
        self.assertEqual(run.turns[0].move, "RESPECT_REJECTION")
        self.assertEqual(run.state["mode"], "HANDOFF")

    def test_supported_tool_check_uses_real_catalog_evidence(self):
        def factory(conn, conversation, _text):
            async def understand(_context, _text):
                return Understanding(
                    intent=Intent.PRICE,
                    product_query="laptop",
                    is_question=True,
                    needs_evidence=True,
                )

            async def compose(*_args):
                return "La Laptop cuesta 100 USD."

            return (
                understand,
                adapters.build_tools(conn, conversation),
                compose,
            )

        run = eval_runner.run_scenario(
            self.conn,
            scenario(expect={"tools": ["catalog.get"]}),
            adapters_factory=factory,
        )
        check = next(check for check in run.checks if check.name == "tools")
        self.assertEqual(check.status, "pass")
        self.assertIn("catalog.get", check.actual)

    def test_sale_tool_is_supported_when_the_runtime_reports_it(self):
        run = eval_runner.run_scenario(
            self.conn,
            scenario(expect={"tools": ["sales.create_sale"]}),
            adapters_factory=self._fake(
                tools=ToolSnapshot(evidence=("sales.create_sale",))
            ),
        )
        check = next(check for check in run.checks if check.name == "tools")
        self.assertEqual(check.status, "pass")

    def test_unknown_tool_is_not_reported_as_a_pass(self):
        run = eval_runner.run_scenario(
            self.conn,
            scenario(expect={"tools": ["voice.call"]}),
            adapters_factory=self._fake(),
        )
        check = next(check for check in run.checks if check.name == "tools")
        self.assertEqual(check.status, "unsupported")

    def test_composer_failure_is_absorbed_as_a_safe_reply(self):
        run = eval_runner.run_scenario(
            self.conn,
            scenario(
                expect={
                    "turn_status": "OK",
                    "visible_error": False,
                }
            ),
            adapters_factory=self._fake(compose_error=RuntimeError("model down")),
        )
        statuses = {check.name: check.status for check in run.checks}
        self.assertEqual(statuses["turn_status"], "pass")
        self.assertEqual(statuses["visible_error"], "pass")
        self.assertTrue(run.turns[0].reply)
        self.assertIsNone(run.turns[0].error)
        event_types = [
            row["type"]
            for row in self.conn.execute(
                "SELECT type FROM conversation_events WHERE conversation_id = ?",
                (run.state["conversation_id"],),
            )
        ]
        self.assertIn("composer_failed", event_types)

    def test_a_hard_failure_is_visible_and_recorded(self):
        run = eval_runner.run_scenario(
            self.conn,
            scenario(expect={"turn_status": "FAILED", "visible_error": True}),
            adapters_factory=self._fake(
                understand_error=RuntimeError("nlu down")
            ),
        )
        statuses = {check.name: check.status for check in run.checks}
        self.assertEqual(statuses["turn_status"], "pass")
        self.assertEqual(statuses["visible_error"], "pass")
        self.assertIn("RuntimeError", run.turns[0].error)

    def test_a_turn_that_does_not_fail_is_not_reported_as_failed(self):
        run = eval_runner.run_scenario(
            self.conn,
            scenario(expect={"turn_status": "FAILED"}),
            adapters_factory=self._fake(),
        )
        check = next(check for check in run.checks if check.name == "turn_status")
        self.assertEqual(check.status, "fail")
        self.assertEqual(check.actual, "OK")
