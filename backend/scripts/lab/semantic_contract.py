"""Lab: can the local 4B fill a semantic turn contract instead of regexes?

This is an experiment, not production code. It asks the configured LLM for a
typed `TurnUnderstanding` and compares it with the real phrases from the
2026-11-29 Telegram test. The goal is to decide whether v2 can replace the
regex/slot policy with a semantic contract, or needs a stronger/remote model.

Usage (from backend/, with the LLM server running):

    .venv\\Scripts\\python.exe scripts\\lab\\semantic_contract.py

The first run used no few-shot examples (2/12); the current prompt includes six
examples (6/12). Extraction of requested_specs and customer_data was reliable;
intent and rejection were not.
"""

import json
import re
import sys
import unicodedata
from pathlib import Path

import httpx

BACKEND = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BACKEND))

from cuadra import config  # noqa: E402

SCHEMA = {
    "type": "object",
    "properties": {
        "intent": {
            "type": "string",
            "enum": [
                "consulta_precio",
                "consulta_stock",
                "consulta_dato",
                "comparar",
                "comprar",
                "queja",
                "otro",
            ],
        },
        "product": {"type": ["string", "null"]},
        "quantity": {"type": ["integer", "null"], "minimum": 1},
        "requested_specs": {"type": "array", "items": {"type": "string"}},
        "rejection": {"type": "boolean"},
        "cancel_order": {"type": ["string", "null"]},
        "customer_data": {
            "type": "object",
            "properties": {
                "zone": {"type": ["string", "null"]},
                "address": {"type": ["string", "null"]},
                "phone": {"type": ["string", "null"]},
            },
            "required": ["zone", "address", "phone"],
            "additionalProperties": False,
        },
        "needs_clarification": {"type": "boolean"},
        "confidence": {"type": "number", "minimum": 0.0, "maximum": 1.0},
    },
    "required": [
        "intent",
        "product",
        "quantity",
        "requested_specs",
        "rejection",
        "cancel_order",
        "customer_data",
        "needs_clarification",
        "confidence",
    ],
    "additionalProperties": False,
}

PROMPT = """\
Eres el intérprete de turnos de Cuadra, un agente de ventas.
Analiza el ÚLTIMO mensaje del cliente usando el historial. Devuelve solo JSON.

Reglas:
- intent: la intención comercial del último mensaje.
- product: producto mencionado o implícito; null si no hay.
- quantity: unidades pedidas; null si no las dice.
- requested_specs: datos técnicos que pide del producto, en singular y sinónimos
  canónicos (peso, color, garantia, bateria, material, medidas, compatibilidad,
  procesador, memoria, almacenamiento, pantalla). Una pregunta "cuanto pesa"
  pide "peso"; "de que color" pide "color".
- rejection: true si rechaza el producto o el pedido; false si solo corrige,
  cambia de producto o pregunta.
- cancel_order: código V-XXXXXX si cancela un pedido concreto; null si no.
- customer_data: extrae zona, dirección y teléfono aunque vengan mezclados en
  una sola frase. No inventes; null si no aparecen.
- needs_clarification: true si el mensaje es demasiado ambiguo para actuar.
- confidence: 0.0-1.0.

Ejemplos:
- "cuanto pesa el mouse" → consulta_dato, requested_specs ["peso"].
- "de que color es el teclado" → consulta_dato, requested_specs ["color"].
- "tiene garantia" → consulta_dato, requested_specs ["garantia"].
- "no lo quiero" → otro, rejection true, requested_specs [].
- "ya no quiero V-000007" → otro, rejection true, cancel_order "V-000007".
- "no, mejor el otro" → otro, rejection false, product null.
"""

CASES = [
    {
        "id": "peso_1",
        "history": [
            {"role": "user", "content": "quiero un eval mouse"},
            {"role": "assistant", "content": "Son 15 USD. ¿Me confirmas zona, dirección y teléfono?"},
        ],
        "text": "cuanto pesa el eval mouse",
        "expect": {"intent": "consulta_dato", "product": "mouse", "specs": {"peso"}, "rejection": False},
    },
    {
        "id": "peso_2",
        "history": [
            {"role": "user", "content": "quiero un eval mouse"},
            {"role": "assistant", "content": "Son 15 USD. ¿Me confirmas zona, dirección y teléfono?"},
        ],
        "text": "necesito saber cuanto pesa",
        "expect": {"intent": "consulta_dato", "product": "mouse", "specs": {"peso"}, "rejection": False},
    },
    {
        "id": "peso_3",
        "history": [
            {"role": "user", "content": "y el mouse, cuanto pesa"},
            {"role": "assistant", "content": "Esto es lo que tengo de EVAL Mouse: Mouse inalámbrico de evaluación. · conexion: USB 2.4 GHz."},
        ],
        "text": "su peso",
        "expect": {"intent": "consulta_dato", "product": "mouse", "specs": {"peso"}, "rejection": False},
    },
    {
        "id": "reject_1",
        "history": [
            {"role": "user", "content": "quiero 2 EVAL Mouse"},
            {"role": "assistant", "content": "Son 30 USD por 2 x EVAL Mouse. ¿Me pasas zona, dirección y teléfono?"},
        ],
        "text": "no lo quiero",
        "expect": {"intent": "otro", "product": "mouse", "rejection": True, "specs": set()},
    },
    {
        "id": "reject_2",
        "history": [
            {"role": "user", "content": "quiero un eval mouse"},
            {"role": "assistant", "content": "Son 15 USD. ¿Me pasas zona, dirección y teléfono?"},
        ],
        "text": "no, ya no me interesa",
        "expect": {"intent": "otro", "product": "mouse", "rejection": True, "specs": set()},
    },
    {
        "id": "cancel_1",
        "history": [
            {"role": "assistant", "content": "Tu pedido V-000007 quedó registrado. El almacén confirmará la entrega."},
            {"role": "user", "content": "vale, gracias"},
        ],
        "text": "ya no quiero V-000007",
        "expect": {"intent": "otro", "product": None, "rejection": True, "cancel": "V-000007", "specs": set()},
    },
    {
        "id": "zone_1",
        "history": [
            {"role": "assistant", "content": "¿Me confirmas zona, dirección y teléfono?"},
        ],
        "text": "calle 5, entre 55 y 5555, numero 88, 67676767, Playa",
        "expect": {
            "intent": "comprar",
            "product": None,
            "rejection": False,
            "zone": "playa",
            "address_has": "calle 5",
            "phone": "67676767",
            "specs": set(),
        },
    },
    {
        "id": "typo_1",
        "history": [
            {"role": "user", "content": "no lo quiero"},
            {"role": "assistant", "content": "Sin problema, lo dejamos para cuando quieras."},
        ],
        "text": "Vale, quieroun eval mouse",
        "expect": {"intent": "comprar", "product": "mouse", "rejection": False, "specs": set()},
    },
    {
        "id": "qty_1",
        "history": [
            {"role": "assistant", "content": "EVAL Mouse x2: 30 USD. ¿Me pasas zona, dirección y teléfono?"},
        ],
        "text": "solo quiero uno",
        "expect": {"intent": "comprar", "product": "mouse", "quantity": 1, "rejection": False, "specs": set()},
    },
    {
        "id": "color_1",
        "history": [
            {"role": "user", "content": "que tienes de accesorios"},
            {"role": "assistant", "content": "Tengo EVAL Mouse, EVAL Teclado y EVAL Audífonos."},
        ],
        "text": "de que color es el teclado",
        "expect": {"intent": "consulta_dato", "product": "teclado", "specs": {"color"}, "rejection": False},
    },
    {
        "id": "warranty_1",
        "history": [
            {"role": "user", "content": "quiero un eval mouse"},
            {"role": "assistant", "content": "Son 15 USD. ¿Me confirmas zona, dirección y teléfono?"},
        ],
        "text": "tiene garantia",
        "expect": {"intent": "consulta_dato", "product": "mouse", "specs": {"garantia"}, "rejection": False},
    },
    {
        "id": "switch_1",
        "history": [
            {"role": "assistant", "content": "Tengo EVAL Teclado y EVAL Mouse. ¿Cuál te interesa?"},
        ],
        "text": "no, mejor el otro",
        "expect": {"intent": "otro", "product": None, "rejection": False, "specs": set()},
    },
]


def fold(value):
    text = unicodedata.normalize("NFKD", str(value or "").lower())
    return "".join(c for c in text if not unicodedata.combining(c))


def parse(raw):
    text = raw.strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\n?", "", text)
        text = re.sub(r"\n?```$", "", text)
    return json.loads(text)


def call(client, case):
    messages = [{"role": "system", "content": PROMPT}]
    messages.extend(case["history"])
    messages.append({"role": "user", "content": case["text"]})
    payload = {
        "messages": messages,
        "temperature": 0.0,
        "stream": False,
        "response_format": {
            "type": "json_schema",
            "json_schema": {
                "name": "turn_understanding",
                "strict": True,
                "schema": SCHEMA,
            },
        },
    }
    if "opencode.ai" in config.LLM_BASE_URL:
        payload["model"] = config.LLM_MODEL
    headers = (
        {"Authorization": f"Bearer {config.LLM_API_KEY}"}
        if config.LLM_API_KEY
        else {}
    )
    if "opencode.ai" in config.LLM_BASE_URL:
        # OpenCode Go requires a stable session id and a client user agent.
        headers.update(
            {
                "User-Agent": "cuadra-lab/1.0",
                "x-opencode-session": "cuadra-semantic-lab",
            }
        )
    response = client.post("/chat/completions", json=payload, headers=headers)
    if response.status_code == 400:
        print("  structured 400:", response.text[:500])
        payload.pop("response_format")
        response = client.post("/chat/completions", json=payload, headers=headers)
    if response.status_code >= 400:
        print("  http error:", response.status_code, response.text[:1000])
    response.raise_for_status()
    data = response.json()
    raw = ((data.get("choices") or [{}])[0].get("message") or {}).get("content", "")
    return parse(raw)


def check(case, got):
    exp = case["expect"]
    failures = []
    if "intent" in exp and got.get("intent") != exp["intent"]:
        failures.append(f"intent={got.get('intent')!r} expected={exp['intent']!r}")
    if "product" in exp:
        want = exp["product"]
        have = fold(got.get("product"))
        if want is None and have not in ("", "none", "null"):
            failures.append(f"product={got.get('product')!r} expected=None")
        elif want is not None and want not in have:
            failures.append(f"product={got.get('product')!r} expected~{want!r}")
    if "quantity" in exp and got.get("quantity") != exp["quantity"]:
        failures.append(f"quantity={got.get('quantity')!r} expected={exp['quantity']!r}")
    if "rejection" in exp and bool(got.get("rejection")) != exp["rejection"]:
        failures.append(f"rejection={got.get('rejection')!r} expected={exp['rejection']!r}")
    if "cancel" in exp and fold(got.get("cancel_order")) != fold(exp["cancel"]):
        failures.append(f"cancel={got.get('cancel_order')!r} expected={exp['cancel']!r}")
    if "specs" in exp:
        have = {fold(v) for v in (got.get("requested_specs") or [])}
        want = {fold(v) for v in exp["specs"]}
        if want and not want <= have:
            failures.append(f"specs={sorted(have)} expected>={sorted(want)}")
        if not want and have:
            failures.append(f"specs={sorted(have)} expected=[]")
    data = got.get("customer_data") or {}
    if "zone" in exp and fold(data.get("zone")) != fold(exp["zone"]):
        failures.append(f"zone={data.get('zone')!r} expected={exp['zone']!r}")
    if "address_has" in exp and fold(exp["address_has"]) not in fold(data.get("address")):
        failures.append(f"address={data.get('address')!r} expected contains {exp['address_has']!r}")
    if "phone" in exp and fold(exp["phone"]) not in fold(data.get("phone")):
        failures.append(f"phone={data.get('phone')!r} expected={exp['phone']!r}")
    return failures


def main():
    passed = 0
    results = []
    with httpx.Client(
        base_url=config.LLM_BASE_URL.rstrip("/"),
        timeout=httpx.Timeout(120.0, connect=10.0),
    ) as client:
        for case in CASES:
            try:
                got = call(client, case)
            except Exception as exc:
                print(f"{case['id']}: ERROR {type(exc).__name__}: {exc}")
                results.append({"id": case["id"], "error": str(exc)})
                continue
            failures = check(case, got)
            if not failures:
                passed += 1
            print(f"\n{case['id']}: {'OK' if not failures else 'FAIL'}")
            print("  text:", case["text"])
            print("  got :", json.dumps(got, ensure_ascii=False))
            if failures:
                for failure in failures:
                    print("   -", failure)
            results.append(
                {
                    "id": case["id"],
                    "text": case["text"],
                    "expect": case["expect"],
                    "got": got,
                    "failures": failures,
                }
            )
    report = {
        "base_url": config.LLM_BASE_URL,
        "model": config.LLM_MODEL,
        "passed": passed,
        "total": len(CASES),
        "results": results,
    }
    out = BACKEND / "data" / "logs" / "semantic_contract.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, default=list),
        encoding="utf-8",
    )
    print(f"\nPASS {passed}/{len(CASES)}")
    print(f"report: {out}")


if __name__ == "__main__":
    main()
