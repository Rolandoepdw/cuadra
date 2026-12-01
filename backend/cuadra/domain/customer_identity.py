"""CI identity and audited merge candidates for v2.

CI does not auto-merge. It records a normalized identity, surfaces candidates
and lets the operator approve or reject the merge. The actual history move stays
in `customer_panel.merge`.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone

from cuadra.domain import conversations, customer_panel
from cuadra.domain.errors import Invalid, NotFound

CANDIDATE_STATUSES = ("OPEN", "APPROVED", "REJECTED", "MERGED")
_CI_CLEAN = re.compile(r"[^0-9a-zA-Z]")
_CI_MIN = 5
_CI_MAX = 30


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def normalize_ci(value: str | None) -> str | None:
    if value is None:
        return None
    text = _CI_CLEAN.sub("", str(value)).upper()
    if not (_CI_MIN <= len(text) <= _CI_MAX):
        return None
    return text


def _row_to_candidate(row) -> dict:
    candidate = dict(row)
    candidate["evidence"] = json.loads(candidate.pop("evidence_json") or "{}")
    return candidate


def get_candidate(conn, candidate_id: int) -> dict:
    row = conn.execute(
        "SELECT * FROM customer_merge_candidates WHERE id = ?", (candidate_id,)
    ).fetchone()
    if row is None:
        raise NotFound(f"merge candidate {candidate_id} not found")
    return _row_to_candidate(row)


def list_candidates(conn, status: str = "OPEN") -> list[dict]:
    rows = conn.execute(
        """SELECT c.*, s.name AS source_name, t.name AS target_name
             FROM customer_merge_candidates c
             JOIN customers s ON s.id = c.source_customer_id
             JOIN customers t ON t.id = c.target_customer_id
            WHERE c.status = ?
            ORDER BY c.created_at DESC, c.id DESC""",
        (status,),
    ).fetchall()
    return [_row_to_candidate(row) for row in rows]


def _find_candidate(conn, source_id: int, target_id: int) -> dict | None:
    row = conn.execute(
        """SELECT * FROM customer_merge_candidates
            WHERE (source_customer_id = ? AND target_customer_id = ?)
               OR (source_customer_id = ? AND target_customer_id = ?)
            LIMIT 1""",
        (source_id, target_id, target_id, source_id),
    ).fetchone()
    return _row_to_candidate(row) if row else None


def record_ci(
    conn,
    customer_id: int,
    value: str,
    *,
    verified: bool = False,
    source: str = "operator",
) -> dict:
    """Store a CI, return shared-CI candidates and never merge automatically."""
    normalized = normalize_ci(value)
    if normalized is None:
        raise ValueError("CI must have 5-30 letters or digits")
    conversations.get_customer(conn, customer_id)
    stamp = _now()
    with conn:
        row = conn.execute(
            """SELECT * FROM customer_ci
                WHERE customer_id = ? AND normalized = ?""",
            (customer_id, normalized),
        ).fetchone()
        if row is None:
            conn.execute(
                """INSERT INTO customer_ci
                   (customer_id, value, normalized, verified, source,
                    created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (customer_id, value, normalized, 1 if verified else 0, source, stamp, stamp),
            )
        else:
            conn.execute(
                """UPDATE customer_ci
                      SET value = ?, verified = MAX(verified, ?), source = ?,
                          updated_at = ?
                    WHERE id = ?""",
                (value, 1 if verified else 0, source, stamp, row["id"]),
            )

    matches = [
        int(row["customer_id"])
        for row in conn.execute(
            """SELECT DISTINCT ci.customer_id
                 FROM customer_ci ci
                 JOIN customers c ON c.id = ci.customer_id
                WHERE ci.normalized = ? AND ci.customer_id <> ?
                  AND c.status <> 'MERGED'
                ORDER BY ci.customer_id""",
            (normalized, customer_id),
        ).fetchall()
    ]
    candidate_ids: list[int] = []
    if verified:
        for other_id in matches:
            existing = _find_candidate(conn, customer_id, other_id)
            if existing is not None:
                if existing["status"] in ("OPEN", "APPROVED"):
                    candidate_ids.append(int(existing["id"]))
                continue
            evidence = {
                "normalized": normalized,
                "verified": True,
                "source": source,
            }
            with conn:
                cur = conn.execute(
                    """INSERT INTO customer_merge_candidates
                       (source_customer_id, target_customer_id, reason, status,
                        evidence_json, created_at)
                       VALUES (?, ?, ?, 'OPEN', ?, ?)""",
                    (
                        customer_id,
                        other_id,
                        f"CI compartido: {normalized}",
                        json.dumps(evidence, ensure_ascii=False, separators=(",", ":")),
                        stamp,
                    ),
                )
            candidate_ids.append(int(cur.lastrowid))
    return {
        "ci": normalized,
        "candidate_ids": sorted(set(candidate_ids)),
        "matches": matches,
    }


def approve_candidate(conn, candidate_id: int, *, reason: str | None = None) -> dict:
    candidate = get_candidate(conn, candidate_id)
    if candidate["status"] == "MERGED":
        return candidate
    if candidate["status"] == "REJECTED":
        raise Invalid("candidate was rejected")
    customer_panel.merge(
        conn,
        int(candidate["source_customer_id"]),
        int(candidate["target_customer_id"]),
        reason=reason or candidate["reason"],
    )
    with conn:
        conn.execute(
            """UPDATE customer_merge_candidates
                  SET status = 'MERGED', resolved_at = ?
                WHERE id = ?""",
            (_now(), candidate_id),
        )
    return get_candidate(conn, candidate_id)


def reject_candidate(conn, candidate_id: int, *, reason: str | None = None) -> dict:
    candidate = get_candidate(conn, candidate_id)
    if candidate["status"] == "MERGED":
        raise Invalid("candidate was already merged")
    with conn:
        conn.execute(
            """UPDATE customer_merge_candidates
                  SET status = 'REJECTED', resolved_at = ?
                WHERE id = ?""",
            (_now(), candidate_id),
        )
    if reason:
        with conn:
            conn.execute(
                """UPDATE customer_merge_candidates
                      SET evidence_json = ?
                    WHERE id = ?""",
                (
                    json.dumps(
                        {**candidate["evidence"], "rejection_reason": reason},
                        ensure_ascii=False,
                        separators=(",", ":"),
                    ),
                    candidate_id,
                ),
            )
    return get_candidate(conn, candidate_id)
