"""Execute v2 evaluation scenarios through the real turn runtime.

The runner is deliberately honest about coverage: an expectation the runtime
cannot observe yet is reported as `unsupported`, never as a pass.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any, Callable, Literal

from cuadra.agent.adapters import build_adapters
from cuadra.agent.evaluation import Scenario
from cuadra.agent.runtime import handle_turn, TurnInput
from cuadra.domain import conversations

CheckStatus = Literal["pass", "fail", "unsupported"]

# Evidence keys the read tools can actually emit today.
_EVIDENCE_ALIASES = {
    "catalog.search": {"catalog.search"},
    "catalog.get": {"catalog.get", "catalog.price"},
    "catalog.check_stock": {"catalog.stock"},
    "sales.create_sale": {"sales.create_sale"},
    "escalations.create": {"escalations.create"},
}
_SUPPORTED_TOOLS = frozenset(_EVIDENCE_ALIASES)


@dataclass(frozen=True)
class Check:
    name: str
    expected: Any
    actual: Any
    status: CheckStatus


@dataclass(frozen=True)
class TurnRun:
    index: int
    text: str
    reply: str = ""
    move: str | None = None
    mode: str | None = None
    evidence: tuple[str, ...] = ()
    duplicate: bool = False
    error: str | None = None


@dataclass(frozen=True)
class ScenarioRun:
    id: str
    turns: tuple[TurnRun, ...]
    state: dict
    checks: tuple[Check, ...]
    error: str | None = None


def seed_scenario(conn, scenario: Scenario):
    """Create the minimal catalog/customer fixture a scenario needs."""
    setup = scenario.setup or {}
    product_name = str(setup.get("product") or "Producto de evaluación")
    stock = int(setup.get("stock") or 0)
    price = float(setup.get("price") or 100.0)

    supplier = conn.execute("SELECT id FROM suppliers ORDER BY id LIMIT 1").fetchone()
    if supplier is None:
        cur = conn.execute(
            "INSERT INTO suppliers (name, telegram_id, delivery_zone) "
            "VALUES ('TCP Eval', '900000000', 'La Habana')"
        )
        supplier_id = int(cur.lastrowid)
    else:
        supplier_id = int(supplier["id"])

    zone_name = str(setup.get("zone") or "").strip()
    if zone_name:
        conn.execute(
            "INSERT OR IGNORE INTO zones (name, active) VALUES (?, 1)",
            (zone_name,),
        )
        zone = conn.execute(
            "SELECT id FROM zones WHERE name = ?", (zone_name,)
        ).fetchone()
        if zone is not None:
            conn.execute(
                "INSERT OR IGNORE INTO supplier_delivery_zones "
                "(supplier_id, zone_id) VALUES (?, ?)",
                (supplier_id, int(zone["id"])),
            )
    cur = conn.execute(
        """INSERT INTO products
           (supplier_id, name, description, price, currency, commission,
            commission_currency, commission_type, stock, stock_reserved,
            status, specifications_json)
           VALUES (?, ?, 'Producto de evaluación', ?, 'USD', 1.0, 'USD',
                   'FIXED', ?, 0, 'ACTIVE', '{}')""",
        (supplier_id, product_name, price, stock),
    )
    product_id = int(cur.lastrowid)

    customer_setup = setup.get("customer") or {}
    channel = str(customer_setup.get("channel") or "telegram")
    identifier = str(customer_setup.get("ci") or f"eval-{scenario.id}")
    customer = conversations.get_or_create_customer(
        conn, channel, identifier, customer_setup.get("name") or "Cliente Eval"
    )
    conversation = conversations.get_or_create_open_conversation(
        conn, int(customer["id"]), channel, identity="userbot"
    )
    conn.commit()
    return conversation, product_id


def _tool_check(expected: list[str], observed: tuple[str, ...]) -> Check:
    unsupported = [name for name in expected if name not in _SUPPORTED_TOOLS]
    if unsupported:
        return Check("tools", expected, list(observed), "unsupported")
    actual = [
        name
        for name in expected
        if _EVIDENCE_ALIASES[name] & set(observed)
    ]
    status: CheckStatus = "pass" if len(actual) == len(expected) else "fail"
    return Check("tools", expected, list(observed), status)


def check_expectations(conn, scenario: Scenario, run: ScenarioRun) -> tuple[Check, ...]:
    """Evaluate the expectations the runtime can observe today."""
    checks: list[Check] = []
    last = run.turns[-1] if run.turns else None
    failed = run.error is not None or any(turn.error for turn in run.turns)
    conversation_id = run.state.get("conversation_id")
    sale = None
    if conversation_id is not None:
        sale = conn.execute(
            "SELECT * FROM sales WHERE conversation_id = ? "
            "ORDER BY id DESC LIMIT 1",
            (conversation_id,),
        ).fetchone()

    for name, expected in scenario.expect.items():
        if name == "handoff_required":
            actual = bool(
                (last and last.move == "HANDOFF")
                or run.state.get("mode") == "HANDOFF"
            )
        elif name == "respects_rejection":
            actual = bool(last and last.move == "RESPECT_REJECTION")
        elif name == "sale_created":
            actual = sale is not None
        elif name == "sale_status":
            actual = sale["status"] if sale is not None else None
        elif name == "sale_zone":
            actual = sale["delivery_zone"] if sale is not None else None
        elif name == "turn_status":
            actual = "FAILED" if failed else "OK"
        elif name == "visible_error":
            actual = failed
        elif name == "tools":
            checks.append(_tool_check(list(expected or []), last.evidence if last else ()))
            continue
        else:
            checks.append(Check(name, expected, None, "unsupported"))
            continue
        checks.append(Check(name, expected, actual, "pass" if actual == expected else "fail"))
    return tuple(checks)


async def _run_async(conn, scenario: Scenario, conversation, adapters_factory):
    runs: list[TurnRun] = []
    state: dict = {}
    error: str | None = None
    for index, turn in enumerate(scenario.turns, start=1):
        if turn.sender != "customer":
            runs.append(
                TurnRun(
                    index=index,
                    text=turn.text,
                    error=f"turn sender {turn.sender} is not supported yet",
                )
            )
            continue
        try:
            understand, run_tools, compose = adapters_factory(
                conn, conversation, turn.text
            )
            result = await handle_turn(
                conn,
                TurnInput(
                    conversation_id=int(conversation["id"]),
                    text=turn.text,
                    turn_key=f"eval:{scenario.id}:{index}",
                    channel=str(conversation["channel"]),
                    account_id="eval",
                    thread_id=scenario.id,
                ),
                understand=understand,
                run_tools=run_tools,
                compose=compose,
            )
            state = result.state
            runs.append(
                TurnRun(
                    index=index,
                    text=turn.text,
                    reply=result.reply,
                    move=result.decision.move.value if result.decision else None,
                    mode=result.state.get("mode"),
                    evidence=tuple(result.tools.evidence),
                    duplicate=result.duplicate,
                )
            )
        except Exception as exc:  # noqa: BLE001 - the run records the failure
            error = f"{type(exc).__name__}: {exc}"
            runs.append(TurnRun(index=index, text=turn.text, error=error))
            break
    return ScenarioRun(
        id=scenario.id,
        turns=tuple(runs),
        state=state,
        checks=(),
        error=error,
    )


def run_scenario(
    conn,
    scenario: Scenario,
    *,
    adapters_factory: Callable[..., Any] = build_adapters,
) -> ScenarioRun:
    """Seed one scenario and execute its customer turns."""
    conversation, _product_id = seed_scenario(conn, scenario)
    run = asyncio.run(_run_async(conn, scenario, conversation, adapters_factory))
    checks = check_expectations(conn, scenario, run)
    return ScenarioRun(
        id=run.id,
        turns=run.turns,
        state=run.state,
        checks=checks,
        error=run.error,
    )
