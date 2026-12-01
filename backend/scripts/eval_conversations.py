"""Validate and inspect the reusable v2 conversation catalog.

The execution runner will attach to the v2 runtime when it exists. This first
gate is deliberate: the catalog contract must be valid before it can become a
baseline.

Usage (from backend/):

    .venv\\Scripts\\python.exe scripts/eval_conversations.py
    .venv\\Scripts\\python.exe scripts/eval_conversations.py --list
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from cuadra.agent.evaluation import CATALOG_DIR, load_scenarios  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", default=str(CATALOG_DIR))
    parser.add_argument("--list", action="store_true")
    args = parser.parse_args()
    try:
        scenarios = load_scenarios(Path(args.catalog))
    except (ValueError, FileNotFoundError) as exc:
        print(f"ERROR: {exc}")
        return 1
    if args.list:
        for scenario in scenarios:
            print(f"{scenario.id:<38} {', '.join(scenario.tags)}")
    tags = Counter(tag for scenario in scenarios for tag in scenario.tags)
    print(f"{len(scenarios)} scenarios valid")
    print("tags: " + ", ".join(f"{tag}={count}" for tag, count in sorted(tags.items())))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
