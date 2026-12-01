"""Reusable conversation-scenario contract for v2 evaluation."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

BACKEND_DIR = Path(__file__).resolve().parents[2]
CATALOG_DIR = BACKEND_DIR / "tests" / "golden" / "conversations"


class TurnIn(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    sender: Literal["customer", "tcp", "operator"] = Field(alias="from")
    text: str = Field(min_length=1)


class Scenario(BaseModel):
    id: str = Field(pattern=r"^[a-z0-9][a-z0-9-]*$")
    version: int = Field(ge=1)
    schema_version: int = Field(ge=1)
    tags: list[str] = Field(min_length=1)
    setup: dict[str, Any]
    turns: list[TurnIn] = Field(min_length=1)
    expect: dict[str, Any] = Field(min_length=1)
    model: str | None = None
    notes: str | None = None


def _iter_files(path: Path) -> list[Path]:
    if path.is_file():
        return [path]
    if not path.is_dir():
        raise FileNotFoundError(f"scenario catalog not found: {path}")
    return sorted(path.glob("*.jsonl"))


def load_scenarios(path: Path | None = None) -> list[Scenario]:
    """Load JSONL scenarios, validating every line and rejecting duplicate IDs."""
    catalog = path or CATALOG_DIR
    scenarios: list[Scenario] = []
    seen: set[str] = set()
    for file in _iter_files(catalog):
        for line_number, raw in enumerate(
            file.read_text(encoding="utf-8").splitlines(), start=1
        ):
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            try:
                data = json.loads(line)
                scenario = Scenario.model_validate(data)
            except (json.JSONDecodeError, ValidationError) as exc:
                raise ValueError(f"{file.name}:{line_number}: {exc}") from exc
            if scenario.id in seen:
                raise ValueError(f"duplicate scenario id: {scenario.id}")
            seen.add(scenario.id)
            scenarios.append(scenario)
    return scenarios
