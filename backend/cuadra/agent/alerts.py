"""Minimal operator alerts for v2 failures.

Alerts are persisted for the future operations panel and for SQL triage. They
are best-effort: an alert write must never turn a successful turn into a failed
one.
"""

from __future__ import annotations

import json
import logging

log = logging.getLogger("cuadra.alerts")

SEVERITIES = ("info", "warning", "critical")


def record(
    conn,
    kind: str,
    title: str,
    *,
    severity: str = "warning",
    entity: str | None = None,
    entity_id: int | None = None,
    details: dict | None = None,
    dedupe_key: str | None = None,
) -> dict | None:
    """Persist one alert, deduplicated by `dedupe_key` when provided."""
    if severity not in SEVERITIES:
        severity = "warning"
    body = json.dumps(details or {}, ensure_ascii=False, separators=(",", ":"))
    try:
        with conn:
            cur = conn.execute(
                """INSERT OR IGNORE INTO alerts
                   (kind, severity, entity, entity_id, title, details_json,
                    dedupe_key)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (
                    str(kind),
                    severity,
                    entity,
                    entity_id,
                    str(title)[:500],
                    body,
                    dedupe_key,
                ),
            )
        if cur.rowcount == 1:
            row = conn.execute(
                "SELECT * FROM alerts WHERE id = ?", (int(cur.lastrowid),)
            ).fetchone()
            return dict(row) if row is not None else None
    except Exception:  # noqa: BLE001 - alerts are best-effort
        log.exception("could not record alert %s", kind)
    if dedupe_key:
        row = conn.execute(
            "SELECT * FROM alerts WHERE dedupe_key = ?", (dedupe_key,)
        ).fetchone()
        return dict(row) if row is not None else None
    return None
