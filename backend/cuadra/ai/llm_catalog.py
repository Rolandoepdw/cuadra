"""Provider/model catalog for the standard model selector.

One provider owns its credentials and a list of models. The operator chooses
exactly one active model (v1); visibility is per model and belongs to the
operator, not to the provider. Local llama.cpp is a provider of kind ``local``
whose models are the GGUF files in ``CUADRA_LLM_MODELS_DIR``.
"""

from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import urlparse

from cuadra import config, db
from cuadra.ai import gguf
from cuadra.domain import settings

LOCAL_KIND = "local"
REMOTE_KINDS = ("openai", "ollama")
PROVIDER_KINDS = (*REMOTE_KINDS, LOCAL_KIND)


def _now() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _unique_name(conn, base: str) -> str:
    name = base.strip() or "Proveedor"
    candidate, index = name, 2
    while conn.execute(
        "SELECT 1 FROM llm_providers WHERE name = ?", (candidate,)
    ).fetchone():
        candidate = f"{name} ({index})"
        index += 1
    return candidate


def _provider_name(url: str) -> str:
    host = (urlparse(url).hostname or "").lower()
    known = {
        "opencode.ai": "OpenCode Go",
        "openai.com": "OpenAI",
        "openrouter.ai": "OpenRouter",
        "groq.com": "Groq",
        "anthropic.com": "Anthropic",
        "googleapis.com": "Google",
    }
    for suffix, name in known.items():
        if host == suffix or host.endswith("." + suffix):
            return name
    if host:
        clean = host.removeprefix("api.").removeprefix("www.")
        return clean.split(".")[0].replace("-", " ").title()
    return "Proveedor remoto"


def _local_specs() -> list[dict]:
    paths: list[Path] = []
    if config.LLM_MODEL_PATH:
        explicit = Path(config.LLM_MODEL_PATH)
        if explicit.is_file():
            paths.append(explicit)
    if config.LLM_MODELS_DIR.is_dir():
        paths.extend(sorted(config.LLM_MODELS_DIR.glob("*.gguf")))
    seen: set[str] = set()
    specs = []
    for path in paths:
        if path.name in seen:
            continue
        seen.add(path.name)
        try:
            context_max = gguf.context_max(path)
        except Exception:  # noqa: BLE001 — a bad header must not block startup
            context_max = None
        specs.append(
            {
                "model_id": path.name,
                "display_name": path.name,
                "metadata": {
                    "context_max": context_max,
                    "size_bytes": path.stat().st_size,
                },
            }
        )
    return specs


def _model_rows(conn, provider_id: int) -> list[dict]:
    return [
        dict(row)
        for row in conn.execute(
            """SELECT id, model_id, display_name, visible, available,
                      metadata_json, last_seen_at
                 FROM llm_models
                WHERE provider_id = ?
                ORDER BY visible DESC, model_id COLLATE NOCASE""",
            (provider_id,),
        ).fetchall()
    ]


def _provider_row(conn, provider_id: int) -> dict | None:
    row = conn.execute(
        "SELECT * FROM llm_providers WHERE id = ?", (provider_id,)
    ).fetchone()
    return dict(row) if row else None


def _public_provider(row: dict, models: list[dict] | None = None) -> dict:
    return {
        "id": row["id"],
        "name": row["name"],
        "kind": row["kind"],
        "base_url": row["base_url"],
        "api_key_set": bool(row.get("api_key")),
        "enabled": bool(row["enabled"]),
        "models": models or [],
    }


def _local_provider(conn) -> dict:
    row = conn.execute(
        "SELECT * FROM llm_providers WHERE kind = ? ORDER BY id LIMIT 1",
        (LOCAL_KIND,),
    ).fetchone()
    if row is not None:
        return dict(row)
    name = _unique_name(conn, "Local (llama.cpp)")
    cur = conn.execute(
        """INSERT INTO llm_providers (name, kind, base_url, api_key, enabled)
           VALUES (?, ?, ?, '', 1)""",
        (name, LOCAL_KIND, config.LLM_LOCAL_BASE_URL),
    )
    conn.commit()
    return _provider_row(conn, int(cur.lastrowid))


def _upsert_models(conn, provider_id: int, specs: list[dict]) -> list[dict]:
    seen: set[str] = set()
    now = _now()
    for spec in specs:
        model_id = spec["model_id"]
        seen.add(model_id)
        metadata = json.dumps(spec.get("metadata") or {}, ensure_ascii=False)
        row = conn.execute(
            "SELECT id FROM llm_models WHERE provider_id = ? AND model_id = ?",
            (provider_id, model_id),
        ).fetchone()
        if row is None:
            conn.execute(
                """INSERT INTO llm_models
                   (provider_id, model_id, display_name, visible, available,
                    metadata_json, last_seen_at, updated_at)
                   VALUES (?, ?, ?, 1, 1, ?, ?, ?)""",
                (
                    provider_id,
                    model_id,
                    spec.get("display_name") or model_id,
                    metadata,
                    now,
                    now,
                ),
            )
        else:
            conn.execute(
                """UPDATE llm_models
                      SET display_name = ?, available = 1, metadata_json = ?,
                          last_seen_at = ?, updated_at = ?
                    WHERE id = ?""",
                (
                    spec.get("display_name") or model_id,
                    metadata,
                    now,
                    now,
                    row["id"],
                ),
            )
    if seen:
        placeholders = ", ".join("?" for _ in seen)
        conn.execute(
            f"""UPDATE llm_models SET available = 0, updated_at = ?
                 WHERE provider_id = ? AND model_id NOT IN ({placeholders})""",
            (now, provider_id, *sorted(seen)),
        )
    else:
        conn.execute(
            "UPDATE llm_models SET available = 0, updated_at = ? WHERE provider_id = ?",
            (now, provider_id),
        )
    conn.commit()
    return _model_rows(conn, provider_id)


def sync_local_models(conn, provider_id: int | None = None) -> list[dict]:
    """Upsert GGUF files as local models and mark missing ones unavailable."""
    provider = _local_provider(conn)
    provider_id = provider_id or provider["id"]
    return _upsert_models(conn, int(provider_id), _local_specs())


def _ensure_remote_default(conn) -> None:
    legacy_remote = config.LLM_MODE_ENV == "remote" or (
        config.LLM_MODE_ENV == "" and config.LLM_MODE_DEFAULT == "remote"
    )
    if not legacy_remote:
        return
    existing = conn.execute(
        "SELECT 1 FROM llm_providers WHERE kind IN ('openai', 'ollama') LIMIT 1"
    ).fetchone()
    if existing or not config.LLM_BASE_URL or not config.LLM_MODEL:
        return
    kind = config.LLM_PROVIDER if config.LLM_PROVIDER in REMOTE_KINDS else "openai"
    name = _unique_name(conn, _provider_name(config.LLM_BASE_URL))
    cur = conn.execute(
        """INSERT INTO llm_providers
           (name, kind, base_url, api_key, enabled)
           VALUES (?, ?, ?, ?, 1)""",
        (name, kind, config.LLM_BASE_URL, config.LLM_API_KEY),
    )
    conn.commit()
    _upsert_models(
        conn,
        int(cur.lastrowid),
        [{"model_id": config.LLM_MODEL, "display_name": config.LLM_MODEL}],
    )


def _preferred_local(conn) -> dict | None:
    chosen = settings.get(conn, settings.LLM_MODEL_KEY)
    if chosen:
        row = conn.execute(
            """SELECT m.id
                 FROM llm_models m
                 JOIN llm_providers p ON p.id = m.provider_id
                WHERE p.kind = ? AND p.enabled = 1
                  AND m.model_id = ? AND m.available = 1 AND m.visible = 1
                LIMIT 1""",
            (LOCAL_KIND, chosen),
        ).fetchone()
        if row:
            return {"id": int(row["id"])}
    return _first_visible(conn, LOCAL_KIND)


def _first_visible(conn, kind: str | None = None) -> dict | None:
    where = [
        "m.available = 1",
        "m.visible = 1",
        "p.enabled = 1",
    ]
    args: list = []
    if kind == LOCAL_KIND:
        where.append("p.kind = ?")
        args.append(LOCAL_KIND)
    elif kind == "remote":
        where.append("p.kind <> ?")
        args.append(LOCAL_KIND)
    row = conn.execute(
        f"""SELECT m.id
              FROM llm_models m
              JOIN llm_providers p ON p.id = m.provider_id
             WHERE {' AND '.join(where)}
             ORDER BY CASE p.kind WHEN 'local' THEN 1 ELSE 0 END,
                      p.id, m.model_id COLLATE NOCASE
             LIMIT 1""",
        args,
    ).fetchone()
    return {"id": int(row["id"])} if row else None


def active_model(conn) -> dict | None:
    raw = settings.get(conn, settings.LLM_ACTIVE_MODEL_KEY)
    try:
        model_id = int(raw) if raw is not None else 0
    except (TypeError, ValueError):
        return None
    row = conn.execute(
        """SELECT m.id AS model_db_id, m.model_id, m.display_name,
                  m.visible, m.available,
                  p.id AS provider_id, p.name AS provider_name,
                  p.kind AS provider_kind, p.base_url, p.api_key, p.enabled
             FROM llm_models m
             JOIN llm_providers p ON p.id = m.provider_id
            WHERE m.id = ?""",
        (model_id,),
    ).fetchone()
    return dict(row) if row else None


def active_model_id(conn) -> int | None:
    active = active_model(conn)
    return int(active["model_db_id"]) if active else None


def clear_active_model(conn) -> None:
    conn.execute(
        "DELETE FROM settings WHERE key = ?", (settings.LLM_ACTIVE_MODEL_KEY,)
    )
    conn.commit()


def set_active_model(conn, model_db_id: int) -> dict:
    row = conn.execute(
        """SELECT m.*, p.kind AS provider_kind, p.enabled AS provider_enabled
             FROM llm_models m
             JOIN llm_providers p ON p.id = m.provider_id
            WHERE m.id = ?""",
        (model_db_id,),
    ).fetchone()
    if row is None:
        raise ValueError("model not found")
    if not row["available"]:
        raise ValueError("model is not available")
    if not row["provider_enabled"]:
        raise ValueError("provider is disabled")
    if not row["visible"]:
        raise ValueError("model is hidden; show it before selecting it")
    settings.set(conn, settings.LLM_ACTIVE_MODEL_KEY, str(row["id"]))
    if row["provider_kind"] == LOCAL_KIND:
        settings.set(conn, settings.LLM_MODEL_KEY, row["model_id"])
        settings.set(conn, settings.LLM_MODE_KEY, LOCAL_KIND)
    else:
        settings.set(conn, settings.LLM_MODE_KEY, "remote")
    active = active_model(conn)
    if active is None:  # pragma: no cover — the row was just checked
        raise ValueError("could not activate model")
    return active


def ensure_active(conn) -> dict | None:
    active = active_model(conn)
    forced = config.LLM_MODE_ENV or None
    if active and active["available"] and active["enabled"]:
        mismatch = (
            (forced == "local" and active["provider_kind"] != LOCAL_KIND)
            or (forced == "remote" and active["provider_kind"] == LOCAL_KIND)
        )
        if not mismatch:
            if not active["visible"]:
                conn.execute(
                    "UPDATE llm_models SET visible = 1, updated_at = ? WHERE id = ?",
                    (_now(), active["model_db_id"]),
                )
                conn.commit()
                active = active_model(conn)
            return active
    legacy_mode = settings.get(conn, settings.LLM_MODE_KEY)
    preferred_mode = forced or (
        legacy_mode
        if legacy_mode in ("local", "remote")
        else config.LLM_MODE_DEFAULT
    )
    if preferred_mode == "local":
        preferred = _preferred_local(conn)
    else:
        preferred = _first_visible(conn, "remote") or _first_visible(conn)
    if preferred:
        return set_active_model(conn, int(preferred["id"]))
    clear_active_model(conn)
    return None


def ensure_defaults(conn) -> dict | None:
    """Create local/legacy providers and guarantee one usable active model."""
    _local_provider(conn)
    sync_local_models(conn)
    if settings.get(conn, settings.LLM_CATALOG_SEEDED_KEY) != "1":
        _ensure_remote_default(conn)
        settings.set(conn, settings.LLM_CATALOG_SEEDED_KEY, "1")
    return ensure_active(conn)


def list_providers(conn) -> dict:
    providers = []
    rows = conn.execute(
        """SELECT * FROM llm_providers
            ORDER BY CASE kind WHEN 'local' THEN 1 ELSE 0 END,
                     name COLLATE NOCASE, id"""
    ).fetchall()
    for row in rows:
        providers.append(_public_provider(dict(row), _model_rows(conn, row["id"])))
    return {
        "providers": providers,
        "active_model_id": active_model_id(conn),
    }


def create_provider(
    conn,
    *,
    name: str,
    kind: str,
    base_url: str,
    api_key: str = "",
    enabled: bool = True,
) -> dict:
    if kind not in REMOTE_KINDS:
        raise ValueError("kind must be 'openai' or 'ollama'")
    clean_name = name.strip()
    clean_url = base_url.strip().rstrip("/")
    if not clean_name:
        raise ValueError("name is required")
    if not clean_url:
        raise ValueError("base_url is required")
    name = _unique_name(conn, clean_name)
    cur = conn.execute(
        """INSERT INTO llm_providers (name, kind, base_url, api_key, enabled)
           VALUES (?, ?, ?, ?, ?)""",
        (name, kind, clean_url, api_key.strip(), 1 if enabled else 0),
    )
    conn.commit()
    row = _provider_row(conn, int(cur.lastrowid))
    return _public_provider(row, [])


def update_provider(
    conn,
    provider_id: int,
    *,
    name: str | None = None,
    base_url: str | None = None,
    api_key: str | None = None,
    clear_api_key: bool = False,
    enabled: bool | None = None,
) -> dict:
    row = _provider_row(conn, provider_id)
    if row is None:
        raise ValueError("provider not found")
    fields: dict = {}
    if name is not None:
        clean = name.strip()
        if not clean:
            raise ValueError("name is required")
        clash = conn.execute(
            "SELECT 1 FROM llm_providers WHERE name = ? AND id <> ?",
            (clean, provider_id),
        ).fetchone()
        if clash:
            raise ValueError("provider name already exists")
        fields["name"] = clean
    if row["kind"] == LOCAL_KIND:
        # The local endpoint is managed by Cuadra; only its alias/enabled state
        # is editable.
        if base_url is not None or api_key is not None or clear_api_key:
            raise ValueError("local provider endpoint is managed by Cuadra")
    else:
        if base_url is not None:
            clean_url = base_url.strip().rstrip("/")
            if not clean_url:
                raise ValueError("base_url is required")
            fields["base_url"] = clean_url
        if clear_api_key:
            fields["api_key"] = ""
        elif api_key is not None:
            fields["api_key"] = api_key.strip()
    active = active_model(conn)
    if enabled is not None:
        if not enabled and active and int(active["provider_id"]) == provider_id:
            raise ValueError("select another model before disabling this provider")
        fields["enabled"] = 1 if enabled else 0
    if fields:
        fields["updated_at"] = _now()
        clause = ", ".join(f"{key} = ?" for key in fields)
        conn.execute(
            f"UPDATE llm_providers SET {clause} WHERE id = ?",
            (*fields.values(), provider_id),
        )
        conn.commit()
    row = _provider_row(conn, provider_id)
    return _public_provider(row, _model_rows(conn, provider_id))


def delete_provider(conn, provider_id: int) -> None:
    row = _provider_row(conn, provider_id)
    if row is None:
        raise ValueError("provider not found")
    if row["kind"] == LOCAL_KIND:
        raise ValueError("the local provider cannot be deleted")
    active = active_model(conn)
    if active and int(active["provider_id"]) == provider_id:
        raise ValueError("select another model before deleting this provider")
    conn.execute("DELETE FROM llm_models WHERE provider_id = ?", (provider_id,))
    conn.execute("DELETE FROM llm_providers WHERE id = ?", (provider_id,))
    conn.commit()


def set_model_visible(conn, model_db_id: int, visible: bool) -> dict:
    row = conn.execute(
        "SELECT * FROM llm_models WHERE id = ?", (model_db_id,)
    ).fetchone()
    if row is None:
        raise ValueError("model not found")
    if not visible:
        active = active_model(conn)
        if active and int(active["model_db_id"]) == model_db_id:
            raise ValueError("select another model before hiding this one")
    conn.execute(
        "UPDATE llm_models SET visible = ?, updated_at = ? WHERE id = ?",
        (1 if visible else 0, _now(), model_db_id),
    )
    conn.commit()
    updated = conn.execute(
        "SELECT * FROM llm_models WHERE id = ?", (model_db_id,)
    ).fetchone()
    return dict(updated)


def provider_for_refresh(conn, provider_id: int) -> dict:
    row = _provider_row(conn, provider_id)
    if row is None:
        raise ValueError("provider not found")
    return row


def replace_provider_models(conn, provider_id: int, names: list[str]) -> list[dict]:
    specs = [
        {"model_id": name, "display_name": name}
        for name in sorted(set(names))
        if name.strip()
    ]
    return _upsert_models(conn, provider_id, specs)
