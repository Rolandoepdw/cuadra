"""Seed a rich, synthetic database for screenshots and portfolio demos.

This script is intentionally separate from the real database. It creates
`data/portfolio.db` by default and never writes `data/cuadra.db` unless the
operator explicitly passes `--force` with a path named `cuadra.db`.

It fills every dashboard view: catalog, categories, zones, TCPs, customers,
conversations, escalations, sales, finance, broadcasts, groups, strategy,
audit, logs, traces, metrics and queue. All names, phones, CIs, addresses and
messages are synthetic.

Usage (from backend/):

    .venv\\Scripts\\python.exe scripts/seed_portfolio.py --reset
    .venv\\Scripts\\python.exe scripts/seed_portfolio.py --db data/portfolio.db --reset
"""

from __future__ import annotations

import argparse
import io
import json
import random
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from cuadra import config, db  # noqa: E402
from cuadra.domain import (  # noqa: E402
    catalog,
    conversations,
    customer_panel,
    customers,
    escalations,
    events,
    sales,
    settings,
)

random.seed(20261130)

ZONES = (
    "Playa",
    "Marianao",
    "Centro Habana",
    "La Lisa",
    "Boyeros",
    "Habana del Este",
    "San Miguel",
    "Diez de Octubre",
)

CATEGORIES = (
    "Laptops",
    "Smartphones",
    "Accesorios",
    "Audio",
    "Gaming",
    "Motos",
    "Hogar",
)

SUPPLIERS = (
    {
        "name": "TecnoHabana",
        "alias": "Tecnología y accesorios",
        "handle": "@tecnohabana",
        "peer": "700000001",
        "zones": ("Playa", "Marianao", "Centro Habana", "La Lisa"),
        "phone": "55510001",
    },
    {
        "name": "Distribuidora Caribe",
        "alias": "Importación y distribución",
        "handle": "@distcaribe",
        "peer": "700000002",
        "zones": ("Playa", "Marianao", "Centro Habana", "Habana del Este"),
        "phone": "55510002",
    },
    {
        "name": "Oriente Import",
        "alias": "Tecnología del oriente",
        "handle": "@orienteimport",
        "peer": "700000003",
        "zones": ("La Lisa", "Boyeros", "San Miguel", "Diez de Octubre"),
        "phone": "55510003",
    },
)

# supplier index, category, name, price, commission, stock, status, description, specs
PRODUCTS = (
    (0, "Laptops", "Laptop Lenovo IdeaPad 3", 650, 30, 6, "ACTIVE",
     "Laptop para estudio y trabajo con pantalla Full HD.", {"procesador": "Intel Core i5-1135G7", "ram": "8 GB", "almacenamiento": "512 GB SSD", "pantalla": "15.6 pulgadas"}),
    (0, "Laptops", "Laptop HP Pavilion 15", 780, 35, 4, "ACTIVE",
     "Laptop ligera con acabado plateado y teclado retroiluminado.", {"procesador": "AMD Ryzen 5 5500U", "ram": "12 GB", "almacenamiento": "512 GB SSD", "pantalla": "15.6 pulgadas"}),
    (1, "Laptops", "Laptop ASUS VivoBook 14", 720, 32, 3, "ACTIVE",
     "Laptop compacta para movilidad y productividad.", {"procesador": "Intel Core i5-1235U", "ram": "16 GB", "almacenamiento": "512 GB SSD", "pantalla": "14 pulgadas"}),
    (0, "Laptops", "Laptop Gamer Acer Nitro 5", 1150, 50, 2, "ACTIVE",
     "Laptop gamer con gráfica dedicada y refrigeración reforzada.", {"procesador": "Intel Core i7-11800H", "ram": "16 GB", "almacenamiento": "1 TB SSD", "pantalla": "15.6 pulgadas 144 Hz"}),
    (0, "Smartphones", "Xiaomi Redmi Note 13", 220, 12, 12, "ACTIVE",
     "Smartphone con cámara de 108 MP y carga rápida.", {"memoria": "8 GB", "almacenamiento": "256 GB", "bateria": "5000 mAh", "pantalla": "6.67 pulgadas"}),
    (1, "Smartphones", "Samsung Galaxy A15", 190, 10, 9, "ACTIVE",
     "Smartphone equilibrado para uso diario.", {"memoria": "6 GB", "almacenamiento": "128 GB", "bateria": "5000 mAh", "pantalla": "6.5 pulgadas"}),
    (1, "Smartphones", "iPhone 13 128 GB", 520, 28, 0, "OUT_OF_STOCK",
     "iPhone con pantalla OLED y cámara dual.", {"memoria": "4 GB", "almacenamiento": "128 GB", "bateria": "3240 mAh", "pantalla": "6.1 pulgadas"}),
    (2, "Smartphones", "Motorola Moto G54", 175, 9, 7, "ACTIVE",
     "Smartphone con batería de larga duración.", {"memoria": "8 GB", "almacenamiento": "256 GB", "bateria": "5000 mAh", "pantalla": "6.5 pulgadas"}),
    (0, "Accesorios", "Mouse Logitech M170", 12, 2, 40, "ACTIVE",
     "Mouse inalámbrico compacto para oficina.", {"conexion": "USB 2.4 GHz", "color": "negro"}),
    (0, "Accesorios", "Teclado Mecánico Redragon K552", 38, 5, 15, "ACTIVE",
     "Teclado mecánico compacto con retroiluminación roja.", {"tipo": "mecánico", "color": "negro", "conexion": "USB"}),
    (1, "Accesorios", "Audífonos Bluetooth JBL Tune 510BT", 32, 4, 18, "ACTIVE",
     "Audífonos on-ear con sonido JBL Pure Bass.", {"bateria": "40 horas", "conexion": "Bluetooth 5.0", "color": "negro"}),
    (2, "Accesorios", "Cargador USB-C 65W", 25, 3, 22, "ACTIVE",
     "Cargador rápido para laptop y teléfono.", {"potencia": "65 W", "conexion": "USB-C"}),
    (0, "Accesorios", "Power Bank 20000 mAh", 35, 4, 14, "ACTIVE",
     "Batería portátil con dos puertos USB.", {"capacidad": "20000 mAh", "conexion": "USB-A / USB-C"}),
    (1, "Accesorios", "Hub USB-C 7 en 1", 28, 3, 10, "ACTIVE",
     "Adaptador con HDMI, USB y lector de tarjetas.", {"puertos": "HDMI, USB 3.0, SD, microSD"}),
    (2, "Accesorios", "Webcam Full HD 1080p", 42, 5, 6, "ACTIVE",
     "Cámara web con micrófono integrado para videollamadas.", {"resolucion": "1080p", "conexion": "USB"}),
    (0, "Audio", "Bocina Bluetooth JBL Go 4", 48, 6, 8, "ACTIVE",
     "Bocina portátil resistente al agua.", {"bateria": "7 horas", "conexion": "Bluetooth 5.3"}),
    (1, "Audio", "Audífonos Gamer HyperX Cloud II", 85, 10, 5, "ACTIVE",
     "Audífonos con sonido envolvente y micrófono desmontable.", {"conexion": "USB / 3.5 mm", "color": "rojo"}),
    (2, "Audio", "Barra de Sonido Samsung", 120, 12, 3, "ACTIVE",
     "Barra de sonido para TV con Bluetooth.", {"potencia": "60 W", "conexion": "Bluetooth / óptico"}),
    (0, "Gaming", "Consola PlayStation 5 Slim", 620, 35, 0, "OUT_OF_STOCK",
     "Consola de nueva generación con lector de discos.", {"almacenamiento": "1 TB SSD", "resolucion": "4K"}),
    (1, "Gaming", "Control DualSense", 75, 7, 9, "ACTIVE",
     "Control inalámbrico con respuesta háptica.", {"conexion": "Bluetooth", "color": "blanco"}),
    (2, "Gaming", "Silla Gamer Reclinable", 180, 18, 4, "ACTIVE",
     "Silla ergonómica con soporte lumbar y reclinación.", {"material": "cuero sintético", "color": "negro"}),
    (0, "Motos", "Moto Eléctrica 2000W", 1250, 80, 2, "ACTIVE",
     "Moto eléctrica para ciudad con batería extraíble.", {"motor": "2000 W", "autonomia": "80 km", "bateria": "60 V"}),
    (1, "Motos", "Scooter Eléctrico 500W", 480, 35, 3, "PAUSED",
     "Scooter ligero para trayectos cortos.", {"motor": "500 W", "autonomia": "35 km"}),
    (2, "Hogar", "Freidora de Aire 5L", 95, 9, 7, "ACTIVE",
     "Freidora de aire con canasta antiadherente.", {"capacidad": "5 L", "potencia": "1500 W"}),
    (0, "Hogar", "Cafetera Eléctrica 12 Tazas", 55, 5, 6, "ACTIVE",
     "Cafetera programable con jarra de vidrio.", {"capacidad": "12 tazas", "potencia": "900 W"}),
    (1, "Hogar", "Ventilador de Torre", 70, 7, 5, "ACTIVE",
     "Ventilador silencioso con control remoto.", {"potencia": "45 W", "altura": "90 cm"}),
    (2, "Hogar", "Freidora de Aire 5L CUP", 45000, 2000, 4, "ACTIVE",
     "Freidora de aire para el mercado nacional.", {"capacidad": "5 L", "potencia": "1500 W"}, "CUP"),
)

CUSTOMERS = (
    ("Ana Rodríguez", "5550101", "Playa", "Calle 23 #456, Playa", "85010112345", "telegram", "ACTIVE", ("vip", "recurrente"), ("reclamos_repetidos",)),
    ("Luis Fernández", "5550102", "Marianao", "Avenida 51 #1204, Marianao", "88020223456", "whatsapp", "ACTIVE", ("precio",), ("muchas_preguntas_sin_compra",)),
    ("María López", "5550103", "Centro Habana", "Calle San Rafael #88, Centro Habana", "90030334567", "telegram", "ACTIVE", ("vip",), ()),
    ("Carlos Pérez", "5550104", "Playa", "Calle 8 #321, Playa", "87040445678", "telegram", "ACTIVE", ("mayorista",), ()),
    ("Daniela Torres", "5550105", "La Lisa", "Calle 190 #45, La Lisa", "92050556789", "whatsapp", "ACTIVE", ("nuevo",), ()),
    ("Jorge Ramírez", "5550106", "Boyeros", "Avenida Rancho Boyeros #12, Boyeros", "86060667890", "telegram", "ACTIVE", ("recurrente",), ("flood",)),
    ("Yusmila Castillo", "5550107", "Habana del Este", "Calle 3ra #18, Habana del Este", "91070778901", "whatsapp", "ACTIVE", ("precio", "dudoso"), ("posible_duplicado",)),
    ("Pedro González", "5550108", "San Miguel", "Calle 10 #204, San Miguel", "84080889012", "telegram", "ACTIVE", (), ()),
    ("Laura Méndez", "5550109", "Diez de Octubre", "Calle 20 #315, Diez de Octubre", "93090990123", "telegram", "ACTIVE", ("vip",), ()),
    ("Raúl Herrera", "5550110", "Playa", "Calle 42 #7, Playa", "85011001234", "whatsapp", "BLOCKED", ("bloqueado",), ("abuso_verbal",)),
    ("Sofía Navarro", "5550111", "Marianao", "Calle 80 #33, Marianao", "88021112345", "telegram", "ACTIVE", ("recurrente",), ()),
    ("Miguel Ángel Ruiz", "5550112", "Centro Habana", "Calle Águila #210, Centro Habana", "90031223456", "whatsapp", "ACTIVE", ("precio",), ()),
    ("Claudia Peña", "5550113", "La Lisa", "Calle 25 #18, La Lisa", "92041334567", "telegram", "ACTIVE", ("nuevo",), ()),
    ("Ernesto Vidal", "5550114", "Boyeros", "Calle 100 #45, Boyeros", "86051445678", "telegram", "ACTIVE", (), ("reclamos_repetidos",)),
    ("Isabel Morejón", "5550115", "Habana del Este", "Calle 5ta #9, Habana del Este", "91061556789", "whatsapp", "SPAM", ("spam",), ("flood", "scraping_catalogo")),
    ("Andrés Cárdenas", "5550116", "San Miguel", "Calle 15 #88, San Miguel", "84071667890", "telegram", "ACTIVE", ("mayorista",), ()),
    ("Patricia León", "5550117", "Diez de Octubre", "Calle 30 #12, Diez de Octubre", "93081778901", "whatsapp", "ACTIVE", ("vip", "recurrente"), ()),
    ("Felipe Domínguez", "5550118", "Playa", "Calle 60 #25, Playa", "85091889012", "telegram", "ACTIVE", ("precio",), ()),
    ("Natalia Sosa", "5550119", "Marianao", "Calle 108 #40, Marianao", "88101990123", "telegram", "ACTIVE", ("nuevo",), ()),
    ("Roberto Acosta", "5550120", "Centro Habana", "Calle Neptuno #55, Centro Habana", "90112001234", "whatsapp", "ACTIVE", ("recurrente",), ("posible_duplicado",)),
    ("Carmen Bravo", "5550121", "La Lisa", "Calle 150 #22, La Lisa", "92122112345", "telegram", "ACTIVE", (), ()),
    ("Héctor Fuentes", "5550122", "Boyeros", "Calle 120 #8, Boyeros", "86132223456", "whatsapp", "ACTIVE", ("precio",), ()),
    ("Gloria Reyes", "5550123", "Habana del Este", "Calle 7ma #14, Habana del Este", "91142334567", "telegram", "ACTIVE", ("vip",), ()),
    ("Mario Salazar", "5550124", "San Miguel", "Calle 18 #66, San Miguel", "84152445678", "telegram", "ACTIVE", ("mayorista",), ()),
)

PRODUCT_MESSAGES = (
    "Hola, busco una laptop para la escuela.",
    "Buenas, ¿qué precio tiene el mouse inalámbrico?",
    "Me interesa el Xiaomi Redmi Note 13.",
    "¿Tienen audífonos Bluetooth disponibles?",
    "Quiero un teclado mecánico para gaming.",
    "¿La moto eléctrica tiene batería extraíble?",
    "Busco una freidora de aire para casa.",
    "¿Me pasas el precio del power bank?",
    "Necesito un cargador USB-C rápido.",
    "¿Qué laptop me recomiendas para diseño?",
    "¿El control DualSense es original?",
    "Quiero dos mouse para la oficina.",
    "¿La barra de sonido se conecta por Bluetooth?",
    "¿Tienen la PlayStation 5 disponible?",
    "Busco un regalo para mi hijo, algo de gaming.",
    "¿Cuánto cuesta el iPhone 13?",
    "Quiero una laptop ligera para viajar.",
    "¿El hub USB-C tiene HDMI?",
    "¿La cafetera es programable?",
    "Necesito un ventilador para el cuarto.",
)


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _ts(days: int = 0, hours: int = 0, minutes: int = 0) -> str:
    moment = datetime.now(timezone.utc) - timedelta(
        days=days, hours=hours, minutes=minutes
    )
    return moment.strftime("%Y-%m-%d %H:%M:%S")


def _set_time(conn, table: str, row_id: int, column: str, value: str) -> None:
    conn.execute(f"UPDATE {table} SET {column} = ? WHERE id = ?", (value, row_id))
    conn.commit()


def _zone(conn, name: str) -> dict:
    row = conn.execute("SELECT * FROM zones WHERE name = ?", (name,)).fetchone()
    if row is not None:
        return dict(row)
    return catalog.create_zone(conn, {"name": name, "active": 1})


def _category(conn, name: str) -> dict:
    row = conn.execute("SELECT * FROM categories WHERE name = ?", (name,)).fetchone()
    if row is not None:
        return dict(row)
    return catalog.create_category(conn, {"name": name, "active": 1})


def _supplier(conn, spec: dict, zone_ids: list[int]) -> dict:
    row = conn.execute(
        "SELECT * FROM suppliers WHERE name = ?", (spec["name"],)
    ).fetchone()
    if row is not None:
        supplier = dict(row)
    else:
        supplier = catalog.create_supplier(
            conn,
            {
                "name": spec["name"],
                "business_alias": spec["alias"],
                "whatsapp_phone": spec["phone"],
                "telegram_id": spec["handle"],
                "telegram_peer_id": spec["peer"],
                "delivery_zone": ", ".join(spec["zones"]),
                "payment_terms": "Efectivo al recibir",
                "priority": 100,
                "notes": "TCP sintético para portafolio.",
                "active": 1,
            },
        )
    catalog.set_supplier_zones(conn, supplier["id"], zone_ids)
    return supplier


def _product(conn, spec: tuple, supplier_ids: list[int], category_ids: dict[str, int]) -> dict:
    supplier_index, category, name, price, commission, stock, status, description, specs, *rest = spec
    currency = rest[0] if rest else "USD"
    row = conn.execute(
        "SELECT * FROM products WHERE supplier_id = ? AND name = ?",
        (supplier_ids[supplier_index], name),
    ).fetchone()
    if row is not None:
        return catalog.get_product(conn, int(row["id"]))
    delivery_zone_ids = [
        int(zone["zone_id"])
        for zone in conn.execute(
            "SELECT zone_id FROM supplier_delivery_zones WHERE supplier_id = ? ORDER BY zone_id",
            (supplier_ids[supplier_index],),
        ).fetchall()
    ]
    product = catalog.create_product(
        conn,
        {
            "supplier_id": supplier_ids[supplier_index],
            "category_ids": [category_ids[category]],
            "name": name,
            "description": description,
            "price": price,
            "currency": currency,
            "commission": commission,
            "commission_currency": currency,
            "commission_type": "FIXED",
            "stock": stock,
            "status": status,
            "specifications": specs,
            "delivery_zone_ids": delivery_zone_ids,
        },
    )
    return product


def _image_bytes(name: str, price: float, currency: str, category: str) -> bytes:
    palette = {
        "Laptops": (31, 41, 55),
        "Smartphones": (30, 64, 175),
        "Accesorios": (15, 118, 110),
        "Audio": (109, 40, 217),
        "Gaming": (153, 27, 27),
        "Motos": (180, 83, 9),
        "Hogar": (22, 101, 52),
    }
    background = palette.get(category, (30, 41, 59))
    img = Image.new("RGB", (900, 620), background)
    draw = ImageDraw.Draw(img)
    draw.rectangle((0, 0, 900, 110), fill=(255, 255, 255))
    draw.text((36, 30), "CUADRA", fill=(15, 23, 42), font=_font(42))
    draw.text((36, 165), name, fill=(255, 255, 255), font=_font(44))
    draw.text(
        (36, 250),
        f"{price:,.2f} {currency}",
        fill=(250, 204, 21),
        font=_font(52),
    )
    draw.text((36, 350), category, fill=(226, 232, 240), font=_font(32))
    draw.text((36, 520), "Producto de demostración", fill=(203, 213, 225), font=_font(24))
    buffer = io.BytesIO()
    img.save(buffer, "JPEG", quality=88)
    return buffer.getvalue()


def _font(size: int):
    for path in (
        r"C:\Windows\Fonts\arial.ttf",
        r"C:\Windows\Fonts\segoeui.ttf",
    ):
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    return ImageFont.load_default()


def _add_image(conn, product: dict) -> None:
    if product.get("images"):
        return
    category = product.get("category_name") or "Producto"
    data = _image_bytes(product["name"], float(product["price"]), product["currency"], category)
    catalog.add_image(conn, int(product["id"]), data)


def _customer(conn, spec: tuple, zone_ids: dict[str, int], index: int) -> dict:
    name, phone, zone, address, ci, channel, status, tags, signals = spec
    identifier = f"portfolio-{phone}"
    customer = conversations.get_or_create_customer(
        conn, channel, identifier, name
    )
    # Keep a deterministic mix: some customers joined this week, others months
    # ago. The Clients panel needs both "Nuevos (7 d)" and returning profiles.
    age_days = (2, 5, 12, 30, 60, 90)[index % 6]
    last_seen_days = random.randint(0, min(3, age_days))
    conn.execute(
        """UPDATE customers
           SET display_name = ?, phone = ?, phone_normalized = ?,
               usual_zone_id = ?, usual_address = ?, status = ?,
               preferences_json = ?, first_seen_at = ?, last_seen_at = ?
           WHERE id = ?""",
        (
            name,
            phone,
            customers.normalize_contact("phone", phone),
            zone_ids[zone],
            address,
            status,
            json.dumps({"ci": ci, "preferred_channel": channel}, ensure_ascii=False),
            _ts(days=age_days),
            _ts(days=last_seen_days),
            customer["id"],
        ),
    )
    conn.commit()
    # A second channel for some customers, so the panel shows multi-channel.
    if int(phone[-1]) % 4 == 0:
        other = "whatsapp" if channel == "telegram" else "telegram"
        try:
            conn.execute(
                """INSERT OR IGNORE INTO customer_channels
                   (customer_id, channel, identifier) VALUES (?, ?, ?)""",
                (customer["id"], other, f"portfolio-{other}-{phone}"),
            )
            conn.commit()
        except Exception:
            pass
    try:
        customers.record_contact(
            conn,
            customer["id"],
            "phone",
            phone,
            source="operator",
            label="Principal",
            verified=True,
        )
    except Exception:
        pass
    customer_panel.add_note(conn, customer["id"], f"CI: {ci} · verificado por operador")
    for tag in tags:
        customer_panel.add_tag(conn, customer["id"], tag)
    for kind in signals:
        conn.execute(
            """INSERT INTO customer_signals
               (customer_id, kind, severity, status, count, evidence_json,
                first_seen_at, last_seen_at)
               VALUES (?, ?, 'warning', 'OPEN', ?, ?, ?, ?)""",
            (
                customer["id"],
                kind,
                random.randint(1, 4),
                json.dumps({"source": "portfolio"}, ensure_ascii=False),
                _ts(days=random.randint(3, 30)),
                _ts(days=random.randint(0, 3)),
            ),
        )
    conn.commit()
    return conversations.get_customer(conn, customer["id"])


def _conversation(
    conn,
    customer: dict,
    channel: str,
    product: dict | None,
    messages: list[tuple[str, str, str, str | None]],
    *,
    status: str,
    days_ago: int,
    stage: str,
    summary: str,
) -> tuple[dict, list[dict]]:
    conversation = conversations.get_or_create_open_conversation(
        conn, customer["id"], channel, identity="userbot"
    )
    stored = []
    for index, (direction, author, body, kind) in enumerate(messages):
        message = conversations.add_message(
            conn,
            conversation["id"],
            direction,
            author,
            type=kind or "text",
            body=body,
            latency_ms=random.randint(900, 4200) if direction == "OUTBOUND" else None,
        )
        _set_time(conn, "messages", int(message["id"]), "created_at", _ts(days=days_ago, minutes=index * 3))
        stored.append(message)
    context = {
        "stage": stage,
        "product_id": product["id"] if product else None,
        "last_intent": "comprar" if stage in ("CAPTURE_DATA", "CONFIRM", "DONE") else "consulta_dato",
        "last_generator": random.choice(("template", "llm")),
        "pending_escalation": status == "WAITING_TCP",
        "summary": summary,
        "last_listing": (
            {"product_ids": [product["id"]], "labels": [product["name"]]}
            if product
            else None
        ),
        "pending_offer": (
            {"kind": "confirm", "product_id": product["id"]}
            if product and stage == "CONFIRM"
            else None
        ),
    }
    conversations.set_context(conn, conversation["id"], context)
    conversations.set_status(conn, conversation["id"], status)
    _set_time(conn, "conversations", int(conversation["id"]), "created_at", _ts(days=days_ago))
    _set_time(conn, "conversations", int(conversation["id"]), "updated_at", _ts(days=days_ago, minutes=len(messages) * 3))
    if status == "CLOSED":
        _set_time(conn, "conversations", int(conversation["id"]), "closed_at", _ts(days=days_ago, minutes=len(messages) * 3 + 5))
    return conversations.get_conversation(conn, conversation["id"]), stored


def _turn(conn, conversation: dict, messages: list[dict], *, intent: str, product: dict | None, stage: str, sale_id: int | None = None) -> None:
    if not messages:
        return
    first, last = messages[0], messages[-1]
    conn.execute(
        """INSERT INTO turns
           (conversation_id, status, first_message_id, last_message_id,
            message_ids_json, due_at, created_at, updated_at, intent, product_id,
            stage, generator, escalated, sale_id, reply_message_id,
            latency_ms, context_tokens, outcome, finished_at)
           VALUES (?, 'DONE', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'ok', ?)""",
        (
            conversation["id"],
            first["id"],
            last["id"],
            json.dumps([m["id"] for m in messages]),
            _ts(days=1),
            _ts(days=1),
            _ts(days=1),
            intent,
            product["id"] if product else None,
            stage,
            random.choice(("template", "llm")),
            1 if stage == "HANDOFF" else 0,
            sale_id,
            last["id"] if last["direction"] == "OUTBOUND" else None,
            random.randint(1800, 5200),
            random.randint(2400, 9600),
            _ts(days=1),
        ),
    )
    conn.commit()


def _sale(conn, customer: dict, conversation: dict, product: dict, zone: str, *, mode: str) -> dict:
    sale = sales.create_sale(
        conn,
        conversation_id=conversation["id"],
        customer_id=customer["id"],
        product_id=product["id"],
        quantity=1,
        recipient_name=customer["name"],
        delivery_zone=zone,
        delivery_address=customer.get("usual_address") or "Calle de prueba #1",
        customer_phone=customer.get("phone") or "5550101",
        mode=mode,
    )
    return sale


def _seed_catalog(conn) -> tuple[dict, dict, dict]:
    zones = {name: _zone(conn, name) for name in ZONES}
    categories = {name: _category(conn, name) for name in CATEGORIES}
    suppliers = []
    for spec in SUPPLIERS:
        zone_ids = [zones[name]["id"] for name in spec["zones"]]
        suppliers.append(_supplier(conn, spec, zone_ids))
    products = {}
    for spec in PRODUCTS:
        product = _product(conn, spec, [s["id"] for s in suppliers], {k: v["id"] for k, v in categories.items()})
        products[product["name"]] = product
        _add_image(conn, product)
    # Keep a few images to show the gallery.
    for name in list(products)[:10]:
        product = catalog.get_product(conn, products[name]["id"])
        if len(product.get("images") or []) == 1:
            _add_image(conn, product)
    return zones, categories, products


def _seed_customers(conn, zones: dict, products: dict) -> list[dict]:
    zone_ids = {name: zone["id"] for name, zone in zones.items()}
    result = []
    for index, spec in enumerate(CUSTOMERS):
        result.append(_customer(conn, spec, zone_ids, index))
    return result


def _seed_conversations(conn, customers_list: list[dict], products: dict) -> list[tuple[dict, list[dict], dict | None]]:
    product_names = list(products)
    result = []
    for index, customer in enumerate(customers_list):
        channel = customer.get("channel") or "telegram"
        # `get_or_create_customer` doesn't return channel; infer from DB.
        row = conn.execute(
            "SELECT channel FROM customer_channels WHERE customer_id = ? ORDER BY id LIMIT 1",
            (customer["id"],),
        ).fetchone()
        channel = row["channel"] if row else "telegram"
        product = products[product_names[index % len(product_names)]]
        intro = PRODUCT_MESSAGES[index % len(PRODUCT_MESSAGES)]
        messages = [
            ("INBOUND", "customer", intro, None),
            (
                "OUTBOUND",
                "bot",
                f"¡Buenas! Tenemos {product['name']} a {product['price']:g} {product['currency']}. ¿Te paso el detalle?",
                None,
            ),
            ("INBOUND", "customer", "Sí, ¿qué incluye?", None),
            (
                "OUTBOUND",
                "bot",
                f"{product['description']} Incluye {', '.join(product.get('customer_specifications', {}).keys()) or 'los accesorios de la ficha'}.",
                None,
            ),
        ]
        if index % 5 == 0:
            messages.append(("INBOUND", "customer", "¿Y el precio final?", None))
            messages.append(
                ("OUTBOUND", "bot", f"El precio es {product['price']:g} {product['currency']}. ¿Te lo reservo?", None)
            )
        if index % 7 == 0:
            messages.append(("INBOUND", "customer", "Te mando un audio con la dirección.", "audio"))
        if index % 9 == 0:
            messages.append(("OUTBOUND", "bot", "Te comparto una foto del producto.", "image"))
        status = "ACTIVE"
        stage = "DISCOVERY"
        if index % 6 == 0:
            status = "WAITING_TCP"
            stage = "HANDOFF"
        elif index % 5 == 0:
            stage = "CONFIRM"
        elif index % 4 == 0:
            stage = "CAPTURE_DATA"
        conversation, stored = _conversation(
            conn,
            customer,
            channel,
            product,
            messages,
            status=status,
            days_ago=index % 6,
            stage=stage,
            summary=f"Cliente interesado en {product['name']}; conversación de portafolio.",
        )
        _turn(
            conn,
            conversation,
            stored,
            intent="consulta_dato" if stage == "DISCOVERY" else "comprar",
            product=product,
            stage=stage,
        )
        result.append((conversation, stored, product))
    return result


def _seed_sales(conn, customers_list: list[dict], conversations_list: list[tuple[dict, list[dict], dict | None]], zones: dict, products: dict) -> list[dict]:
    """Create sales in every state the Finance panel can display."""
    created = []
    # The order is stable so screenshots, filters and finance totals agree.
    plan = (
        "PENDING_APPROVAL",
        "PENDING_DISPATCH",
        "DISPATCHED",
        "CONFIRMED",
        "DELIVERED",
        "SETTLED",
        "CANCELLED",
        "NEEDS_OPERATOR",
    )
    for conversation, messages, product in conversations_list[:12]:
        customer = conversations.get_customer(conn, conversation["customer_id"])
        zone_row = conn.execute(
            """SELECT z.name FROM supplier_delivery_zones sd
               JOIN zones z ON z.id = sd.zone_id
               WHERE sd.supplier_id = ? ORDER BY z.id LIMIT 1""",
            (product["supplier_id"],),
        ).fetchone()
        zone = zone_row["name"] if zone_row else "Playa"
        if zone not in zones:
            zone = "Playa"
        sale_index = len(created)
        target = plan[sale_index % len(plan)]
        mode = (
            "assisted"
            if target in ("PENDING_APPROVAL", "PENDING_DISPATCH")
            else "autonomous"
        )
        try:
            sale = _sale(conn, customer, conversation, product, zone, mode=mode)
        except Exception:
            # An out-of-stock or paused product stays in the catalog but cannot
            # produce a sale. The next conversation takes this state in the plan.
            continue
        try:
            if target == "PENDING_DISPATCH":
                sale = sales.approve(conn, sale["id"])
            elif target not in ("PENDING_APPROVAL",):
                sale = sales.mark_dispatched(
                    conn, sale["id"], f"tcp-portfolio-{sale['id']}"
                )
                if target == "CONFIRMED":
                    sale = sales.confirm(conn, sale["id"])
                elif target in ("DELIVERED", "SETTLED"):
                    sale = sales.deliver(conn, sale["id"])
                    if target == "SETTLED":
                        sale = sales.settle(conn, sale["id"])
                elif target == "CANCELLED":
                    sale = sales.cancel(conn, sale["id"], "Cliente cambió de opinión")
                elif target == "NEEDS_OPERATOR":
                    sale = sales.mark_needs_operator(
                        conn, sale["id"], "TCP sin respuesta"
                    )
        except Exception:
            # Keep the sale visible even if one synthetic transition is rejected.
            sale = sales.get_sale(conn, sale["id"])
        created.append(sale)
        created_at = _ts(days=sale_index % 8, hours=sale_index)
        _set_time(conn, "sales", int(sale["id"]), "created_at", created_at)
        _set_time(conn, "sales", int(sale["id"]), "updated_at", created_at)
        conn.execute(
            "UPDATE commission_ledger SET created_at = ? WHERE sale_id = ?",
            (created_at, sale["id"]),
        )
        if sale["status"] == "SETTLED":
            conn.execute(
                "UPDATE commission_ledger SET collected_at = ? WHERE sale_id = ?",
                (created_at, sale["id"]),
            )
        if sale_index % 4 == 0:
            conn.execute(
                "UPDATE sales SET followup_sent_at = ? WHERE id = ?",
                (_ts(days=max(0, sale_index % 3)), sale["id"]),
            )
        if sale_index % 7 == 0:
            conn.execute(
                "UPDATE sales SET followup_muted_at = ? WHERE id = ?",
                (_ts(days=max(0, sale_index % 2)), sale["id"]),
            )
        conn.commit()
        _turn(
            conn,
            conversation,
            messages,
            intent="comprar",
            product=product,
            stage="DONE",
            sale_id=int(sale["id"]),
        )
    return created


def _finalize_conversations(
    conn,
    conversations_list: list[tuple[dict, list[dict], dict | None]],
    sales_list: list[dict],
) -> None:
    """Close the conversations whose sale is settled/cancelled and a few old chats.

    The Conversations panel has its own "Cerradas" filter, so a portfolio seed
    must contain closed history, not only live chats.
    """
    sale_by_conversation = {
        int(sale["conversation_id"]): sale
        for sale in sales_list
        if sale.get("conversation_id")
    }
    for index, (conversation, _messages, _product) in enumerate(conversations_list):
        sale = sale_by_conversation.get(int(conversation["id"]))
        status = None
        stage = None
        if sale and sale["status"] in ("SETTLED", "CANCELLED"):
            status, stage = "CLOSED", "DONE"
        elif sale and sale["status"] == "NEEDS_OPERATOR":
            status, stage = "WAITING_TCP", "HANDOFF"
        elif not sale and index % 5 == 0:
            status, stage = "CLOSED", "DONE"
        if status is None:
            continue
        context = conversations.get_context(conn, int(conversation["id"]))
        context["stage"] = stage
        context["pending_escalation"] = status == "WAITING_TCP"
        conversations.set_context(conn, int(conversation["id"]), context)
        conversations.set_status(conn, int(conversation["id"]), status)
        if status == "CLOSED":
            conn.execute(
                "UPDATE conversations SET closed_at = ? WHERE id = ?",
                (_ts(days=index % 3, hours=index), conversation["id"]),
            )
            conn.commit()


def _seed_escalations(conn, conversations_list: list[tuple[dict, list[dict], dict | None]], suppliers: list[dict], products: dict) -> None:
    questions = (
        "¿El mouse tiene garantía de 6 meses?",
        "¿La laptop trae maletín y cargador?",
        "¿El iPhone 13 está disponible en 128 GB?",
        "¿La moto eléctrica incluye casco?",
        "¿La freidora de aire tiene canasta antiadherente?",
        "¿El control DualSense es compatible con PC?",
        "¿La barra de sonido tiene HDMI ARC?",
        "¿El power bank carga una laptop?",
    )
    for index, (conversation, messages, product) in enumerate(conversations_list[:8]):
        supplier = suppliers[index % len(suppliers)]
        try:
            escalation, _ = escalations.create(
                conn,
                conversation_id=conversation["id"],
                supplier_id=supplier["id"],
                question=questions[index],
                product_id=product["id"] if product else None,
            )
        except Exception:
            continue
        _set_time(conn, "escalations", int(escalation["id"]), "created_at", _ts(days=index % 5, hours=index))
        if index % 4 == 0:
            escalations.set_answer(conn, escalation["id"], "Sí, tiene garantía de 6 meses.")
            escalations.resolve(conn, escalation["id"])
        elif index % 4 == 1:
            escalations.set_answer(conn, escalation["id"], "El almacén lo confirma en la próxima ruta.")
        elif index % 4 == 2:
            escalations.mark_timeout(conn, escalation["id"])
        conn.execute(
            "UPDATE escalations SET tcp_message_sent = ? WHERE id = ?",
            (f"Consulta de portafolio {index + 1}", escalation["id"]),
        )
        conn.commit()
        events.log(
            conn,
            "bot",
            "escalation_created",
            entity="escalations",
            entity_id=escalation["id"],
            details={"product_id": product["id"] if product else None},
        )


def _seed_audit(conn, suppliers: list[dict], products: dict) -> None:
    names = list(products)
    zone_ids = [
        int(row["id"])
        for row in conn.execute("SELECT id FROM zones ORDER BY id").fetchall()
    ]
    rows = (
        ("PRICE", "APPLIED", 0.96, "case_id"),
        ("STOCK", "PENDING_REVIEW", 0.71, "single_pending"),
        ("SPECS", "REVERTED", 0.88, "heuristic"),
        ("ZONE", "REJECTED", 0.62, "manual"),
    )
    for index, (kind, status, confidence, method) in enumerate(rows):
        product = products[names[index % len(names)]]
        supplier = suppliers[index % len(suppliers)]
        previous = {
            "price": product["price"],
            "currency": product["currency"],
            "stock": product["stock"],
            "status": product["status"],
            "specifications": dict(product.get("specifications") or {}),
            "delivery_zone_ids": list(product.get("delivery_zone_ids") or []),
        }
        new = {**previous, "specifications": dict(previous["specifications"])}
        if kind == "PRICE":
            new["price"] = round(float(previous["price"]) * 1.05, 2)
        elif kind == "STOCK":
            new["stock"] = int(previous["stock"]) + 5
        elif kind == "SPECS":
            new["specifications"]["garantia"] = "6 meses"
        elif kind == "ZONE":
            current = previous["delivery_zone_ids"]
            new["delivery_zone_ids"] = current[:-1] if current else zone_ids[:1]
        else:
            raise ValueError(f"unknown mutation type: {kind}")
        cur = conn.execute(
            """INSERT INTO catalog_mutation_log
               (product_id, supplier_id, mutation_type, previous_state_json,
                new_state_json, confidence, correlation_method, status,
                applied_by, notes, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'bot', ?, ?)""",
            (
                product["id"],
                supplier["id"],
                kind,
                json.dumps(previous, ensure_ascii=False),
                json.dumps(new, ensure_ascii=False),
                confidence,
                method,
                status,
                "Mutación sintética de portafolio",
                _ts(days=index + 1, hours=index),
            ),
        )
        conn.commit()
        events.log(
            conn,
            "bot",
            "catalog_mutation_" + status.lower(),
            entity="catalog_mutations",
            entity_id=cur.lastrowid,
            details={"product_id": product["id"], "type": kind},
        )


def _seed_broadcasts(conn, suppliers: list[dict], zones: dict, categories: dict, products: dict) -> None:
    group_specs = (
        ("Accesorios Habana", "telegram", "@accesorios_habana", "ACTIVE", ("Accesorios",), ("Playa", "Marianao")),
        ("Tecnología Playa", "telegram", "@tecnologia_playa", "ACTIVE", ("Laptops", "Smartphones"), ("Playa",)),
        ("Gaming Centro", "telegram", "@gaming_centro", "ACTIVE", ("Gaming", "Audio"), ("Centro Habana",)),
        ("Motos La Lisa", "telegram", "@motos_lalisa", "PAUSED", ("Motos",), ("La Lisa", "Boyeros")),
        ("Hogar Diez", "telegram", "@hogar_diez", "ACTIVE", ("Hogar",), ("Diez de Octubre",)),
    )
    group_ids = []
    for index, (name, channel, target, status, cats, zns) in enumerate(group_specs):
        cur = conn.execute(
            """INSERT INTO broadcast_groups
               (channel, target, name, status, max_posts_per_day,
                min_interval_s, max_interval_s, notes, sender, peer_id,
                created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'userbot', ?, ?, ?)""",
            (
                channel,
                target,
                name,
                status,
                8,
                600,
                1800,
                "Grupo sintético de portafolio",
                -1000000000 - index,
                _ts(days=20 - index),
                _ts(days=2, hours=index),
            ),
        )
        group_id = cur.lastrowid
        group_ids.append(group_id)
        for cat in cats:
            conn.execute(
                "INSERT OR IGNORE INTO group_categories (group_id, category_id) VALUES (?, ?)",
                (group_id, categories[cat]["id"]),
            )
        for zone in zns:
            conn.execute(
                "INSERT OR IGNORE INTO group_zones (group_id, zone_id) VALUES (?, ?)",
                (group_id, zones[zone]["id"]),
            )
    conn.commit()

    product_names = list(products)
    templates = (
        "🔥 {producto} disponible\n{descripcion}\nPrecio: {precio} {moneda}\nID: {id}",
        "Hoy tenemos {producto} a {precio} {moneda}. {descripcion}",
        "Oferta de la semana: {producto}. Escribe para coordinar entrega.",
    )
    statuses = ("SCHEDULED", "SENDING", "COMPLETED", "FAILED", "SCHEDULED")
    for index in range(5):
        product = products[product_names[index % len(product_names)]]
        status = statuses[index]
        cur = conn.execute(
            """INSERT INTO broadcasts
               (channel, template, product_id, status, enabled, next_send_at,
                created_at, updated_at)
               VALUES ('telegram', ?, ?, ?, ?, ?, ?, ?)""",
            (
                templates[index % len(templates)],
                product["id"],
                status,
                1 if index != 3 else 0,
                _ts(days=-1, hours=index) if status == "SCHEDULED" else None,
                _ts(days=10 - index),
                _ts(days=2, hours=index),
            ),
        )
        broadcast_id = cur.lastrowid
        for group_index, group_id in enumerate(group_ids[:5]):
            post_status = "SENT" if (index + group_index) % 4 else ("FAILED" if index == 3 else "QUEUED")
            conn.execute(
                """INSERT INTO broadcast_posts
                   (broadcast_id, group_id, channel, sent_text, status, error,
                    sent_at, image_path, attempts, window_start)
                   VALUES (?, ?, 'telegram', ?, ?, ?, ?, ?, ?, ?)""",
                (
                    broadcast_id,
                    group_id,
                    f"{product['name']} a {product['price']:g} {product['currency']}",
                    post_status,
                    "Error sintético de portafolio" if post_status == "FAILED" else None,
                    _ts(days=index + 1, hours=group_index),
                    product.get("main_image"),
                    1 if post_status != "QUEUED" else 0,
                    _ts(days=index + 1),
                ),
            )
        events.log(
            conn,
            "scheduler",
            "broadcast_scheduled",
            entity="broadcasts",
            entity_id=broadcast_id,
            details={"product_id": product["id"], "status": status},
        )


def _seed_observability(conn, conversations_list: list[tuple[dict, list[dict], dict | None]]) -> None:
    event_types = (
        ("bot", "sale_created", "sales", 1),
        ("bot", "sale_confirmed", "sales", 4),
        ("bot", "sale_delivered", "sales", 5),
        ("dashboard", "product_updated", "products", 1),
        ("llm", "grounding_violation", "conversations", 1),
        ("system", "turn_timeout", "conversations", 2),
        ("bot", "escalation_resolved", "escalations", 1),
        ("scheduler", "broadcast_posted", "broadcasts", 1),
        ("system", "job_failed", "jobs", 1),
        ("dashboard", "customer_merged", "customers", 2),
    )
    for index, (source, kind, entity, entity_id) in enumerate(event_types):
        events.log(
            conn,
            source,
            kind,
            entity=entity,
            entity_id=entity_id,
            details={"portfolio": True, "index": index},
        )
        conn.execute(
            "UPDATE events SET created_at = ? WHERE id = (SELECT MAX(id) FROM events)",
            (_ts(days=index % 7, hours=index),),
        )
    conn.commit()

    methods = (
        ("pipeline.handle_turn", True, None),
        ("orchestrator.assemble", True, None),
        ("orchestrator.interpret", True, None),
        ("orchestrator.decide", True, None),
        ("orchestrator.compose", True, None),
        ("orchestrator.persist", True, None),
        ("llm.classify_light", True, None),
        ("llm.compose", True, None),
        ("tool.catalog.search", True, None),
        ("tcp.compose_customer_reply", True, None),
        ("handlers.send_message", True, None),
        ("llm.compose", False, "timeout"),
        ("tool.catalog.search", False, "unavailable"),
    )
    for index, (method, ok, error) in enumerate(methods * 3):
        conversation = conversations_list[index % len(conversations_list)][0]
        conn.execute(
            """INSERT INTO traces
               (timestamp, method, input_json, output_json, ok, error, error_type,
                duration_ms, conversation_id, turn_id, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                _ts(days=index % 7, hours=index % 20),
                method,
                json.dumps({"text": "mensaje sintético"}, ensure_ascii=False),
                json.dumps({"ok": ok, "portfolio": True}, ensure_ascii=False),
                1 if ok else 0,
                error,
                "timeout" if error else None,
                random.randint(80, 5200),
                conversation["id"],
                index + 1,
                _ts(days=index % 7, hours=index % 20),
            ),
        )
    for index in range(18):
        conversation = conversations_list[index % len(conversations_list)][0]
        conn.execute(
            """INSERT INTO llm_calls
               (created_at, conversation_id, purpose, model, schema_name,
                prompt_tokens, output_tokens, latency_ms, ok, error, redacted,
                prompt_text, completion_text)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)""",
            (
                _ts(days=index % 7, hours=index),
                conversation["id"],
                random.choice(("intent", "compose", "summarize", "extract")),
                random.choice(("NVIDIA-Nemotron-3-Nano-4B", "hy4-flash-free")),
                "intent" if index % 3 == 0 else None,
                random.randint(400, 2400),
                random.randint(40, 320),
                random.randint(600, 4600),
                1 if index % 7 else 0,
                "timeout" if index % 7 == 0 else None,
                "Prompt sintético de portafolio",
                "Respuesta sintética de portafolio",
            ),
        )
    for index in range(6):
        conn.execute(
            """INSERT INTO jobs
               (type, payload_json, priority, status, attempts, max_attempts,
                last_error, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, 3, ?, ?, ?)""",
            (
                random.choice(("process_turn", "send_message", "send_broadcast")),
                json.dumps({"portfolio": True, "index": index}, ensure_ascii=False),
                100,
                random.choice(("COMPLETED", "COMPLETED", "PENDING", "FAILED")),
                random.randint(0, 2),
                "Error sintético" if index == 5 else None,
                _ts(days=index % 3, hours=index),
                _ts(days=index % 3, hours=index),
            ),
        )
    conn.commit()


def _seed_settings(conn, zones: dict) -> None:
    try:
        settings.set_broadcast_defaults(
            conn,
            {
                settings.BROADCAST_DEFAULT_MAX_POSTS: 8,
                settings.BROADCAST_DEFAULT_MIN_INTERVAL: 600,
                settings.BROADCAST_DEFAULT_MAX_INTERVAL: 1800,
                settings.BROADCAST_REPEAT_PASSES: 2,
                settings.BROADCAST_REPEAT_WINDOW_DAYS: 7,
            },
        )
        settings.set_transport_policy(conn, "coordinated")
        sales.set_sale_mode(conn, "hybrid")
        settings.set_sales_followup_mode(conn, "shadow")
        settings.set_broadcast_publishing(conn, True)
        settings.set(conn, settings.LLM_MODEL_KEY, "NVIDIA-Nemotron-3-Nano-4B-Q4_K_M.gguf")
        settings.set(conn, settings.LLM_CTX_KEY, "16384")
    except Exception:
        pass


def seed(conn) -> None:
    zones, categories, products = _seed_catalog(conn)
    customers_list = _seed_customers(conn, zones, products)
    conversations_list = _seed_conversations(conn, customers_list, products)
    sales_list = _seed_sales(conn, customers_list, conversations_list, zones, products)
    _finalize_conversations(conn, conversations_list, sales_list)
    suppliers = [dict(row) for row in conn.execute("SELECT * FROM suppliers ORDER BY id")]
    _seed_escalations(conn, conversations_list, suppliers, products)
    _seed_audit(conn, suppliers, products)
    _seed_broadcasts(conn, suppliers, zones, categories, products)
    _seed_settings(conn, zones)
    _seed_observability(conn, conversations_list)
    # A merged identity for the panel.
    try:
        customer_panel.merge(
            conn,
            customers_list[6]["id"],
            customers_list[1]["id"],
            reason="Mismo CI verificado por operador",
        )
    except Exception:
        pass
    conn.commit()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", default=str(BACKEND / "data" / "portfolio.db"))
    parser.add_argument("--reset", action="store_true")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()

    target = Path(args.db)
    if not target.is_absolute():
        target = (BACKEND / target).resolve()
    if target.name == "cuadra.db" and not args.force:
        print("Negado: no escribo la base real sin --force.")
        return 2
    if args.reset:
        for suffix in ("", "-wal", "-shm"):
            path = Path(str(target) + suffix)
            if path.exists():
                path.unlink()
    elif target.exists():
        print(f"Ya existe {target}. Usa --reset para recrearla.")
        return 2

    config.DB_PATH = target
    config.ensure_dirs()
    conn = db.connect()
    try:
        db.apply_migrations(conn)
        seed(conn)
        counts = {}
        for table in (
            "suppliers", "categories", "zones", "products", "product_images",
            "customers", "conversations", "messages", "sales", "escalations",
            "broadcast_groups", "broadcasts", "broadcast_posts", "events",
            "traces", "llm_calls", "catalog_mutation_log",
        ):
            try:
                counts[table] = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            except Exception:
                counts[table] = "n/a"
    finally:
        conn.close()

    print(f"Portfolio DB: {target}")
    for table, count in counts.items():
        print(f"  {table:<24} {count}")
    print("Listo. Arranca el core con CUADRA_DB_PATH apuntando a esta base.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
