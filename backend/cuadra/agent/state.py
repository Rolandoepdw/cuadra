"""Pure fold and durable projection for the v2 conversation ledger."""

from __future__ import annotations

import json

from cuadra.agent import events

_STATE_CHANGE_KEYS = frozenset(
    {"mode", "stage", "focus_product_id", "pending_offer", "facts"}
)


def empty_state(conversation_id: int | None = None) -> dict:
    return {
        "conversation_id": conversation_id,
        "deal_id": None,
        "mode": "DISCOVERY",
        "stage": "OPEN",
        "focus_product_id": None,
        "pending_offer": None,
        "facts": {},
        "state_version": 0,
    }


def apply_event(current: dict, event: dict) -> dict:
    """Pure reducer. Returns a new state; never mutates the input."""
    payload = event.get("payload") or {}
    state = {
        **current,
        "facts": dict(current.get("facts") or {}),
        "pending_offer": current.get("pending_offer"),
    }
    if event.get("deal_id") is not None:
        state["deal_id"] = event["deal_id"]

    kind = event.get("type")
    if kind == "conversation_opened":
        state["mode"] = "DISCOVERY"
        state["stage"] = "OPEN"
    elif kind in ("message_inbound", "message_outbound"):
        pass
    elif kind == "state_changed":
        for key in _STATE_CHANGE_KEYS:
            if key not in payload:
                continue
            if key == "facts":
                state["facts"].update(payload.get("facts") or {})
            elif key == "pending_offer":
                state["pending_offer"] = payload.get("pending_offer")
            else:
                state[key] = payload.get(key)
    elif kind == "deal_linked":
        state["deal_id"] = payload.get("deal_id", state["deal_id"])
    elif kind == "facts_updated":
        state["facts"].update(payload.get("facts") or {})
    elif kind == "offer_set":
        state["pending_offer"] = payload.get("offer")
    elif kind == "offer_cleared":
        state["pending_offer"] = None
    elif kind == "handoff_started":
        state["mode"] = "HANDOFF"
        state["stage"] = "HANDOFF"
    elif kind == "handoff_resolved":
        state["mode"] = "DISCOVERY"
        state["stage"] = "OPEN"
    elif kind == "conversation_closed":
        state["stage"] = "CLOSED"
    elif kind == "sale_created":
        # The deal/sale domain remains authoritative; the policy emits the exact
        # stage change separately.
        pass
    elif kind == "guardrail_violation":
        # Audit-only: the reply was rejected, so conversation state is unchanged.
        pass
    elif kind == "composer_failed":
        # Audit-only: the deterministic fallback owns the reply and state.
        pass
    else:  # pragma: no cover — append_event validates the catalog
        raise ValueError(f"unknown event type: {kind}")

    state["state_version"] = int(current.get("state_version") or 0) + 1
    return state


def fold(event_rows: list[dict], *, conversation_id: int | None = None) -> dict:
    if conversation_id is None and event_rows:
        conversation_id = event_rows[0].get("conversation_id")
    state = empty_state(conversation_id)
    for event in sorted(event_rows, key=lambda row: int(row.get("id") or 0)):
        state = apply_event(state, event)
    return state


def project(conn, conversation_id: int) -> dict:
    """Rebuild `conversation_state` from the full ledger and return it."""
    rows = events.list_events(conn, conversation_id)
    state = fold(rows, conversation_id=conversation_id)
    last_event_id = int(rows[-1]["id"]) if rows else 0
    with conn:
        conn.execute(
            """INSERT INTO conversation_state
               (conversation_id, deal_id, mode, stage, focus_product_id,
                pending_offer_json, facts_json, state_version, last_event_id,
                updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'))
               ON CONFLICT(conversation_id) DO UPDATE SET
                   deal_id = excluded.deal_id,
                   mode = excluded.mode,
                   stage = excluded.stage,
                   focus_product_id = excluded.focus_product_id,
                   pending_offer_json = excluded.pending_offer_json,
                   facts_json = excluded.facts_json,
                   state_version = excluded.state_version,
                   last_event_id = excluded.last_event_id,
                   updated_at = excluded.updated_at""",
            (
                conversation_id,
                state["deal_id"],
                state["mode"],
                state["stage"],
                state["focus_product_id"],
                json.dumps(state["pending_offer"], ensure_ascii=False)
                if state["pending_offer"] is not None
                else None,
                json.dumps(state["facts"], ensure_ascii=False, separators=(",", ":")),
                state["state_version"],
                last_event_id,
            ),
        )
    return state


def get_state(conn, conversation_id: int) -> dict | None:
    """Return the projection only when it has folded the whole ledger."""
    row = conn.execute(
        "SELECT * FROM conversation_state WHERE conversation_id = ?",
        (conversation_id,),
    ).fetchone()
    if row is None:
        return None
    current = conn.execute(
        "SELECT COALESCE(MAX(id), 0) FROM conversation_events WHERE conversation_id = ?",
        (conversation_id,),
    ).fetchone()[0]
    if int(row["last_event_id"] or 0) < int(current):
        return None
    state = dict(row)
    state["pending_offer"] = json.loads(state.pop("pending_offer_json") or "null")
    state["facts"] = json.loads(state.pop("facts_json") or "{}")
    return state
