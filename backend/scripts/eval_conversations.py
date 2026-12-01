"""Validate and run the reusable v2 conversation catalog.

Without `--run` this is the catalog gate: every scenario must be valid before it
can become a baseline. With `--run` each scenario executes through the real
`handle_turn` runtime; expectations the runtime cannot observe yet are reported
as `unsupported`, never as passes.

Usage (from backend/):

    .venv\\Scripts\\python.exe scripts/eval_conversations.py
    .venv\\Scripts\\python.exe scripts/eval_conversations.py --list
    .venv\\Scripts\\python.exe scripts/eval_conversations.py --run
    .venv\\Scripts\\python.exe scripts/eval_conversations.py --run --scenario stock-out-offers-alternative
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from collections import Counter
from dataclasses import asdict
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from cuadra import config, db  # noqa: E402
from cuadra.agent import eval_runner  # noqa: E402
from cuadra.agent.evaluation import CATALOG_DIR, load_scenarios  # noqa: E402


def _run_catalog(scenarios, selected: str | None, as_json: bool) -> int:
    chosen = [s for s in scenarios if selected is None or s.id == selected]
    if selected is not None and not chosen:
        print(f"ERROR: scenario not found: {selected}")
        return 1
    failures = 0
    results = []
    old_db = config.DB_PATH
    with tempfile.TemporaryDirectory() as tmp:
        config.DB_PATH = Path(tmp) / "eval.db"
        try:
            conn = db.connect()
            db.apply_migrations(conn)
            try:
                for scenario in chosen:
                    run = eval_runner.run_scenario(conn, scenario)
                    results.append(asdict(run))
                    if run.error or any(check.status == "fail" for check in run.checks):
                        failures += 1
                    if not as_json:
                        print(f"\n{run.id}")
                        for turn in run.turns:
                            label = turn.error or turn.reply
                            print(f"  turn {turn.index} [{turn.move or '-'}]: {label}")
                        for check in run.checks:
                            print(
                                f"  {check.status.upper():<11} {check.name}: "
                                f"expected={check.expected!r} actual={check.actual!r}"
                            )
            finally:
                conn.close()
        finally:
            config.DB_PATH = old_db
    if as_json:
        print(json.dumps(results, ensure_ascii=False, indent=2))
    else:
        supported = Counter(
            check.status for result in results for check in result["checks"]
        )
        print(
            f"\n{len(results)} scenarios executed; "
            f"pass={supported['pass']} fail={supported['fail']} "
            f"unsupported={supported['unsupported']}"
        )
    return 1 if failures else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", default=str(CATALOG_DIR))
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--run", action="store_true")
    parser.add_argument("--scenario", default=None)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    try:
        scenarios = load_scenarios(Path(args.catalog))
    except (ValueError, FileNotFoundError) as exc:
        print(f"ERROR: {exc}")
        return 1
    if args.run:
        return _run_catalog(scenarios, args.scenario, args.json)
    if args.list:
        for scenario in scenarios:
            print(f"{scenario.id:<38} {', '.join(scenario.tags)}")
    tags = Counter(tag for scenario in scenarios for tag in scenario.tags)
    print(f"{len(scenarios)} scenarios valid")
    print("tags: " + ", ".join(f"{tag}={count}" for tag, count in sorted(tags.items())))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
