"""Seed the v2 world: supplier, zones, categories and realistic products.

The catalog lives in `seeds/v2_catalog.json` (versioned). The supplier's
Telegram identifiers live in `data/seed_v2.json` (ignored by git).

`--reset` clears operational and catalog data while preserving
`llm_providers`, `llm_models`, `settings` and `schema_migrations`, so the
model/API-key configuration survives a rebuild. The script takes a backup by
default and refuses to run while another core holds the instance lock.

Usage (from backend/):

    .venv\\Scripts\\python.exe scripts/seed_v2.py --dry-run
    .venv\\Scripts\\python.exe scripts/seed_v2.py --reset
    .venv\\Scripts\\python.exe scripts/seed_v2.py --reset --engine v2
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from cuadra import config, db, instance  # noqa: E402
from cuadra.agent import flags  # noqa: E402
from cuadra.domain import sales, settings  # noqa: E402

CATALOG_PATH = BACKEND / "seeds" / "v2_catalog.json"
SECRETS_PATH = BACKEND / "data" / "seed_v2.json"
ARCHIVE_DIR = BACKEND / "data" / "archive"

KEEP_TABLES = {
    "schema_migrations",
    "llm_providers",
    "llm_models",
    "settings",
}

CONVERSATION_TABLES = (
    "alerts",
    "channel_threads",
    "commission_ledger",
    "conversation_events",
    "conversation_facts",
    "conversation_state",
    "conversations",
    "customer_channels",
    "customer_ci",
    "customer_contacts",
    "customer_merge_candidates",
    "customer_merges",
    "customer_notes",
    "customer_signals",
    "customer_tags",
    "customers",
    "deals",
    "escalations",
    "events",
    "jobs",
    "llm_attempts",
    "llm_calls",
    "llm_usage",
    "messages",
    "outbox",
    "sales",
    "sender_state",
    "traces",
    "turn_decisions",
    "turns",
)


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _backup(path: Path) -> Path:
    ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    target = ARCHIVE_DIR / f"cuadra_pre_seed_v2_{stamp}.db"
    shutil.copy2(path, target)
    return target


def _checkpoint(path: Path) -> None:
    conn = db.connect()
    try:
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        conn.commit()
    finally:
        conn.close()


def _clear_data(conn) -> list[str]:
    """Delete every non-preserved table; keep model config and settings."""
    rows = conn.execute(
        """SELECT name, sql FROM sqlite_master
            WHERE type = 'table'
              AND name NOT LIKE 'sqlite_%'
              AND sql NOT LIKE 'CREATE VIRTUAL%'"""
    ).fetchall()
    names = [
        row["name"]
        for row in rows
        if row["name"] not in KEEP_TABLES
        and row["name"] != "products_fts"
        and not row["name"].startswith("products_fts_")
    ]
    conn.execute("PRAGMA foreign_keys = OFF")
    try:
        for name in names:
            conn.execute(f'DELETE FROM "{name}"')
        for name in names:
            try:
                conn.execute("DELETE FROM sqlite_sequence WHERE name = ?", (name,))
            except Exception:  # noqa: BLE001 - no AUTOINCREMENT table yet
                pass
        try:
            conn.execute("INSERT INTO products_fts(products_fts) VALUES('rebuild')")
        except Exception:  # noqa: BLE001 - FTS may not exist on a very old DB
            pass
        conn.commit()
    finally:
        conn.execute("PRAGMA foreign_keys = ON")
    return names


def _clear_conversations(conn) -> list[str]:
    """Delete operational data while preserving catalog, models and settings."""
    conn.execute("PRAGMA foreign_keys = OFF")
    deleted = []
    try:
        for name in CONVERSATION_TABLES:
            exists = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
                (name,),
            ).fetchone()
            if exists is None:
                continue
            conn.execute(f'DELETE FROM "{name}"')
            try:
                conn.execute("DELETE FROM sqlite_sequence WHERE name = ?", (name,))
            except Exception:  # noqa: BLE001 - table without AUTOINCREMENT
                pass
            deleted.append(name)
        conn.commit()
    finally:
        conn.execute("PRAGMA foreign_keys = ON")
    return deleted


def _upsert_zone(conn, name: str) -> int:
    row = conn.execute("SELECT id FROM zones WHERE name = ?", (name,)).fetchone()
    if row is not None:
        conn.execute("UPDATE zones SET active = 1 WHERE id = ?", (row["id"],))
        return int(row["id"])
    cur = conn.execute("INSERT INTO zones (name, active) VALUES (?, 1)", (name,))
    return int(cur.lastrowid)


def _upsert_category(conn, name: str) -> int:
    row = conn.execute(
        "SELECT id FROM categories WHERE name = ?", (name,)
    ).fetchone()
    if row is not None:
        conn.execute("UPDATE categories SET active = 1 WHERE id = ?", (row["id"],))
        return int(row["id"])
    cur = conn.execute("INSERT INTO categories (name, active) VALUES (?, 1)", (name,))
    return int(cur.lastrowid)


def _upsert_supplier(conn, spec: dict, secrets: dict) -> int:
    telegram_id = (secrets.get("supplier") or {}).get("telegram_id")
    telegram_peer_id = (secrets.get("supplier") or {}).get("telegram_peer_id")
    row = conn.execute(
        "SELECT id FROM suppliers WHERE name = ?", (spec["name"],)
    ).fetchone()
    values = (
        spec.get("business_alias", ""),
        spec.get("whatsapp_phone", ""),
        telegram_id,
        telegram_peer_id,
        spec.get("delivery_zone", ""),
        spec.get("payment_terms", ""),
        int(spec.get("priority", 100)),
        spec.get("notes", ""),
        1 if spec.get("active", 1) else 0,
    )
    if row is not None:
        conn.execute(
            """UPDATE suppliers
                  SET business_alias = ?, whatsapp_phone = ?, telegram_id = ?,
                      telegram_peer_id = ?, delivery_zone = ?, payment_terms = ?,
                      priority = ?, notes = ?, active = ?, updated_at = datetime('now')
                WHERE id = ?""",
            (*values, row["id"]),
        )
        return int(row["id"])
    cur = conn.execute(
        """INSERT INTO suppliers
           (business_alias, whatsapp_phone, telegram_id, telegram_peer_id,
            delivery_zone, payment_terms, priority, notes, active, name)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (*values, spec["name"]),
    )
    return int(cur.lastrowid)


def _upsert_product(conn, spec: dict, supplier_id: int, category_id: int) -> int:
    row = conn.execute(
        "SELECT id FROM products WHERE name = ?", (spec["name"],)
    ).fetchone()
    specifications = json.dumps(
        spec.get("specifications") or {}, ensure_ascii=False
    )
    values = (
        supplier_id,
        category_id,
        spec.get("description", ""),
        float(spec["price"]),
        spec.get("currency", "USD"),
        float(spec.get("commission") or 0),
        spec.get("commission_currency", spec.get("currency", "USD")),
        int(spec.get("stock") or 0),
        spec.get("status", "ACTIVE"),
        specifications,
    )
    if row is not None:
        conn.execute(
            """UPDATE products
                  SET supplier_id = ?, category_id = ?, description = ?,
                      price = ?, currency = ?, commission = ?,
                      commission_currency = ?, stock = ?, status = ?,
                      specifications_json = ?, updated_at = datetime('now')
                WHERE id = ?""",
            (*values, row["id"]),
        )
        return int(row["id"])
    cur = conn.execute(
        """INSERT INTO products
           (supplier_id, category_id, description, price, currency, commission,
            commission_currency, stock, status, specifications_json, name)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (*values, spec["name"]),
    )
    return int(cur.lastrowid)


def seed(conn, catalog: dict, secrets: dict) -> dict:
    zone_ids = {name: _upsert_zone(conn, name) for name in catalog["zones"]}
    category_ids = {
        name: _upsert_category(conn, name) for name in catalog["categories"]
    }
    supplier_id = _upsert_supplier(conn, catalog["supplier"], secrets)

    for zone_id in zone_ids.values():
        conn.execute(
            "INSERT OR IGNORE INTO supplier_delivery_zones "
            "(supplier_id, zone_id) VALUES (?, ?)",
            (supplier_id, zone_id),
        )

    product_ids = []
    for spec in catalog["products"]:
        category = spec["category"]
        if category not in category_ids:
            raise ValueError(f"unknown category in product {spec['name']}: {category}")
        product_id = _upsert_product(
            conn, spec, supplier_id, category_ids[category]
        )
        product_ids.append(product_id)
        conn.execute(
            "INSERT OR IGNORE INTO product_categories "
            "(product_id, category_id, is_primary) VALUES (?, ?, 1)",
            (product_id, category_ids[category]),
        )
        if spec.get("zones"):
            conn.execute(
                "DELETE FROM product_delivery_zones WHERE product_id = ?",
                (product_id,),
            )
            for zone_name in spec["zones"]:
                if zone_name not in zone_ids:
                    raise ValueError(
                        f"unknown zone in product {spec['name']}: {zone_name}"
                    )
                conn.execute(
                    "INSERT OR IGNORE INTO product_delivery_zones "
                    "(product_id, zone_id) VALUES (?, ?)",
                    (product_id, zone_ids[zone_name]),
                )
    conn.commit()
    expected_products = len(catalog["products"])
    actual_products = conn.execute(
        "SELECT COUNT(*) FROM products WHERE supplier_id = ?",
        (supplier_id,),
    ).fetchone()[0]
    if actual_products < expected_products:
        raise RuntimeError(
            f"seed incomplete: expected {expected_products} products, "
            f"found {actual_products}"
        )
    return {
        "supplier_id": supplier_id,
        "zones": len(zone_ids),
        "categories": len(category_ids),
        "products": actual_products,
    }


def reset_conversations(conn, catalog: dict, secrets: dict) -> dict:
    """Clear conversations and guarantee that the base catalog exists."""
    cleared = _clear_conversations(conn)
    manifest = seed(conn, catalog, secrets)
    sales.set_sale_mode(conn, "autonomous")
    settings.set(conn, settings.DELIVERY_TRANSPORT_POLICY, "coordinated")
    return {**manifest, "cleared": cleared}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default=str(config.DB_PATH))
    parser.add_argument("--catalog", default=str(CATALOG_PATH))
    parser.add_argument("--secrets", default=str(SECRETS_PATH))
    reset_group = parser.add_mutually_exclusive_group()
    reset_group.add_argument("--reset", action="store_true")
    reset_group.add_argument(
        "--reset-conversations",
        action="store_true",
        help="clear customers, conversations, sales, escalations and queues",
    )
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--no-backup", action="store_true")
    parser.add_argument("--engine", choices=("v1", "v2"), default=None)
    args = parser.parse_args()

    catalog = _load(Path(args.catalog))
    secrets = _load(Path(args.secrets))
    db_path = Path(args.db).resolve()
    if args.dry_run:
        action = "reset conversations" if args.reset_conversations else "seed"
        print(
            f"would {action}: {len(catalog['products'])} products, "
            f"{len(catalog['zones'])} zones, "
            f"{len(catalog['categories'])} categories in {db_path}"
        )
        print(
            f"supplier={catalog['supplier']['name']} "
            f"reset={args.reset} reset_conversations={args.reset_conversations}"
        )
        return 0

    instance.acquire()
    try:
        config.DB_PATH = db_path
        _checkpoint(db_path)
        if (args.reset or args.reset_conversations) and not args.no_backup:
            backup = _backup(db_path)
            print(f"backup: {backup}")
        conn = db.connect()
        try:
            applied = db.apply_migrations(conn)
            if args.reset_conversations:
                manifest = reset_conversations(conn, catalog, secrets)
                cleared = manifest.pop("cleared")
            else:
                cleared = _clear_data(conn) if args.reset else []
                manifest = seed(conn, catalog, secrets)
            if args.engine:
                flags.set_engine(conn, args.engine)
            sales.set_sale_mode(conn, "autonomous")
            settings.set(conn, settings.DELIVERY_TRANSPORT_POLICY, "coordinated")
        finally:
            conn.close()
    finally:
        instance.release()

    if cleared:
        print(f"cleared {len(cleared)} tables")
    if applied:
        print(f"migrations applied: {', '.join(applied)}")
    print(
        f"seeded supplier #{manifest['supplier_id']} "
        f"({catalog['supplier']['name']} / "
        f"{catalog['supplier'].get('business_alias', '')})"
    )
    print(
        f"zones={manifest['zones']} categories={manifest['categories']} "
        f"products={manifest['products']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
