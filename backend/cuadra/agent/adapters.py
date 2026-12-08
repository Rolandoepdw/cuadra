"""Transitional adapters: v2 contracts on top of the v1 model and read tools.

The v2 runtime owns the turn (ledger, policy, outbox). These adapters only
translate: classify the message, collect catalog evidence and compose the reply.
They are deliberately small and replaceable by the v2 model gateway later.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field, replace
from typing import Any

from cuadra import config
from cuadra.ai import guardrails, llm, prompts
from cuadra.ai.context import ContextBuilder, build_nlu_messages
from cuadra.ai.tools import base as tools_base
from cuadra.ai.tools import catalog as catalog_tools
from cuadra.ai.tools import escalations as escalations_tools
from cuadra.ai.tools import memory as memory_tools
from cuadra.ai.tools import sales as sales_tools
from cuadra.ai.turn.guards import _guard_context
from cuadra.agent import events, model_gateway
from cuadra.agent.contracts import Intent, Move, TurnContext, Understanding
from cuadra.agent.errors import GuardrailViolation
from cuadra.agent.runtime import ToolSnapshot
from cuadra.domain import catalog, conversations

_INTENT_MAP = {
    "consulta_precio": Intent.PRICE,
    "consulta_stock": Intent.STOCK,
    "consulta_dato": Intent.SPEC,
    "comparar": Intent.COMPARE,
    "comprar": Intent.BUY,
    "queja": Intent.COMPLAINT,
    "otro": Intent.OTHER,
}

_QUESTION_INTENTS = frozenset(
    {Intent.PRICE, Intent.STOCK, Intent.SPEC, Intent.COMPARE}
)

# The v1 light NLU has no rejection label; keep the same conservative phrases
# the sale flow already protects so v2 never keeps pushing after a "no".
_REJECTION = re.compile(
    r"\bno\s+lo\s+quiero\b|"
    r"\bno\s+me\s+interesa\b|"
    r"\bno\s*,?\s*gracias\b|"
    r"\bya\s+no\b|"
    r"\bd[eé]jalo\b|"
    r"\bolv[ií]dalo\b",
    re.IGNORECASE,
)

# The v1 light NLU has no abuse label either. Keep this list narrow and
# deterministic: safety must not depend on the model's mood.
_ABUSIVE = re.compile(
    r"\b(?:idiota|imb[eé]cil|est[uú]pido|pendej[oa]|"
    r"hij[oa]\s+de\s+puta|puta|mierda|basura|in[uú]til|"
    r"no\s+me\s+jodas|que\s+te\s+den)\b",
    re.IGNORECASE,
)

_SMALL_TALK = re.compile(
    r"^\s*(?:hola|holi|buenas|buenos\s+d[ií]as|buenas\s+tardes|"
    r"buenas\s+noches|hey|saludos|qu[eé]\s+tal|gracias|muchas\s+gracias)\b",
    re.IGNORECASE,
)

_LIST_REQUEST = re.compile(
    r"\b(?:cu[aá]les|qu[eé] tienes|listado|cat[aá]logo|opciones|"
    r"disponibles|mu[eé]strame|dame una lista|busco|buscando|necesito)\b",
    re.IGNORECASE,
)

_PRICE_OBJECTION = re.compile(
    r"\b(?:est[aá] muy caro|muy caro|caro|costoso|descuento|rebaja|"
    r"fuera de presupuesto|no me alcanza)\b",
    re.IGNORECASE,
)

_SUPPLIER_MENTION = re.compile(r"\b(proveedor|almac[eé]n|tcp)\b", re.IGNORECASE)
_SUPPLIER_ACTION = re.compile(
    r"\b(consult|verific|revis|pregunt|averig|confirm|aviso|avisar|respond)\w*",
    re.IGNORECASE,
)


def _promises_supplier(reply: str) -> bool:
    """True when the reply promises a supplier check without an action behind it."""
    return bool(
        _SUPPLIER_MENTION.search(reply or "")
        and _SUPPLIER_ACTION.search(reply or "")
    )


_AFFIRMATIVE = re.compile(
    r"^\s*(?:s[ií]|dale|ok(?:ay)?|confirmo|confirmado|claro|de acuerdo|"
    r"perfecto|vamos|lo quiero|lo llevo|res[eé]rvamelo|res[eé]rvalo|pa'?lante)\b",
    re.IGNORECASE,
)


@dataclass
class _ToolFrame:
    """Minimum `TurnFrame` contract used by the closed tool registry."""

    conn: Any
    conversation: dict
    text: str = ""
    cache: dict = field(default_factory=dict)


def build_registry() -> tools_base.Registry:
    """Fresh closed registry; v2 does not depend on the orchestrator import."""
    registry = tools_base.Registry()
    catalog_tools.register(registry)
    sales_tools.register(registry)
    memory_tools.register(registry)
    escalations_tools.register(registry)
    return registry


def map_intent(intent: llm.Intent, text: str = "") -> Understanding:
    """Translate the v1 NLU shape into the pure v2 contract."""
    mapped = _INTENT_MAP.get(intent.intencion, Intent.OTHER)
    objection = "precio" if _PRICE_OBJECTION.search(text or "") else None
    if objection is not None:
        mapped = Intent.OBJECTION
    if (
        mapped == Intent.OTHER
        and not objection
        and not intent.producto
        and _SMALL_TALK.search(text or "")
    ):
        mapped = Intent.SMALL_TALK
    is_question = (
        mapped in _QUESTION_INTENTS or bool(intent.datos_faltantes)
    ) and objection is None
    return Understanding(
        intent=mapped,
        product_query=intent.producto,
        quantity=intent.cantidad,
        missing_fields=tuple(dict.fromkeys(intent.datos_faltantes or ())),
        objection=objection,
        is_question=is_question,
        needs_evidence=is_question,
        rejected=bool(_REJECTION.search(text or "")),
        confirms=bool(_AFFIRMATIVE.match(text or "")),
        list_request=bool(_LIST_REQUEST.search(text or ""))
        and not intent.producto,
        abusive=bool(_ABUSIVE.search(text or "")),
        confidence=float(intent.confianza),
    )


def build_understand(conn, conversation):
    """Return the runtime `understand` adapter for one conversation."""

    async def understand(_context: TurnContext, text: str) -> Understanding:
        history = conversations.recent_messages(
            conn, int(conversation["id"]), limit=config.HISTORY_WINDOW
        )
        messages = build_nlu_messages(history, text)
        send = model_gateway.chat_fn(
            conn, conversation_id=int(conversation["id"])
        )
        intent = await llm.classify_light(
            messages,
            text,
            conversation_id=int(conversation["id"]),
            chat_fn=send,
        )
        return map_intent(intent, text)

    return understand


def _tool_error(result: tools_base.ToolResult) -> dict:
    return {
        "tool": result.source,
        "code": result.error.code if result.error else "error",
        "message": result.error.message if result.error else "",
        "empty_reason": result.empty_reason,
    }


def build_tools(conn, conversation, *, registry=None):
    """Return the runtime `run_tools` adapter.

    Only read tools are called. A failed or empty read leaves the evidence
    empty, which makes the policy hand off instead of inventing an answer.
    """
    tools = registry or build_registry()

    async def run_tools(
        context: TurnContext, understanding: Understanding
    ) -> ToolSnapshot:
        frame = _ToolFrame(conn=conn, conversation=conversation)
        evidence: list[str] = []
        data: dict[str, Any] = {}
        errors: list[dict] = []

        query = (understanding.product_query or "").strip()
        product_id = understanding.product_id or context.focus_product_id
        candidates: list[dict] = []

        if understanding.list_request and not query:
            rows = catalog.list_products(conn, status="ACTIVE")[:5]
            candidates = [
                {
                    "id": int(product["id"]),
                    "name": product["name"],
                    "categories": list(product.get("categories") or []),
                    "price": float(product["price"]),
                    "currency": product["currency"],
                    "stock": catalog.available_units(product),
                    "status": product["status"],
                    "availability": catalog.availability_of(product),
                    "highlights": catalog.product_highlights(product),
                }
                for product in rows
            ]
            data["candidates"] = candidates
            evidence.append("catalog.list")

        if query:
            search = tools.run("catalog.search", {"query": query, "limit": 5}, frame)
            if search.ok and isinstance(search.data, dict):
                candidates = list(search.data.get("products") or [])
                data["search"] = search.data
                if candidates:
                    product_id = int(candidates[0]["id"])
                    evidence.append("catalog.search")
                else:
                    data["empty_reason"] = search.empty_reason or "no_match"
            else:
                errors.append(_tool_error(search))

        if product_id is not None and not understanding.list_request:
            detail = tools.run("catalog.get", {"product_id": int(product_id)}, frame)
            if detail.ok and isinstance(detail.data, dict):
                data["focus_product_id"] = int(product_id)
                data["product"] = detail.data
                evidence.append("catalog.get")
                if detail.data.get("precio") is not None:
                    evidence.append("catalog.price")
            else:
                errors.append(_tool_error(detail))

        if (
            product_id is not None
            and understanding.intent == Intent.STOCK
            and not understanding.list_request
        ):
            stock = tools.run(
                "catalog.check_stock",
                {"product_id": int(product_id), "quantity": int(understanding.quantity or 1)},
                frame,
            )
            if stock.ok:
                data["stock"] = stock.data
                evidence.append("catalog.stock")
            else:
                errors.append(_tool_error(stock))

        if errors:
            data["errors"] = errors
        if candidates:
            data["candidates"] = candidates
        return ToolSnapshot(evidence=tuple(evidence), data=data)

    return run_tools


def _public_evidence(tools: ToolSnapshot) -> list[dict]:
    evidence: list[dict] = []
    candidates = tools.data.get("candidates")
    if isinstance(candidates, list) and candidates:
        evidence.append(
            {
                "tool": "catalog.search",
                "data": {
                    "products": [
                        {
                            key: row.get(key)
                            for key in (
                                "id",
                                "name",
                                "price",
                                "currency",
                                "stock",
                                "status",
                                "availability",
                            )
                        }
                        for row in candidates
                        if isinstance(row, dict)
                    ]
                },
            }
        )
    product = tools.data.get("product")
    if isinstance(product, dict):
        evidence.append({"tool": "catalog.get", "data": product})
    stock = tools.data.get("stock")
    if isinstance(stock, dict):
        evidence.append({"tool": "catalog.check_stock", "data": stock})
    sale = tools.data.get("sale")
    if isinstance(sale, dict):
        evidence.append(
            {
                "tool": "sales.create_sale",
                "data": {
                    key: sale.get(key)
                    for key in (
                        "id",
                        "order_code",
                        "product_id",
                        "quantity",
                        "amount",
                        "currency",
                        "status",
                    )
                },
            }
        )
    return evidence


def build_compose(conn, conversation, text: str):
    """Return the runtime `compose` adapter for one turn."""

    async def compose(context, understanding, decision, tools) -> str:
        history = conversations.recent_messages(
            conn, int(conversation["id"]), limit=config.HISTORY_WINDOW
        )
        legacy_context = conversations.get_context(conn, int(conversation["id"]))
        product_id = tools.data.get("focus_product_id")
        product = None
        if product_id is not None:
            try:
                product = catalog.get_product(conn, int(product_id))
            except catalog.NotFound:
                product = None
        # `catalog.search` returns the public CatalogProduct shape, which has no
        # supplier_id. ContextBuilder renders internal product rows, so hydrate
        # candidates here instead of leaking internal fields through the tool.
        candidates = []
        seen_candidates: set[int] = set()
        for row in tools.data.get("candidates") or []:
            if not isinstance(row, dict) or row.get("id") is None:
                continue
            candidate_id = int(row["id"])
            if candidate_id == product_id or candidate_id in seen_candidates:
                continue
            try:
                candidate = catalog.get_product(conn, candidate_id)
            except catalog.NotFound:
                continue
            seen_candidates.add(candidate_id)
            candidates.append(candidate)
        guard_context = _guard_context(
            product,
            candidates,
            legacy_context,
            product_source="intent",
        )
        latest_sale = conn.execute(
            """SELECT * FROM sales WHERE conversation_id = ?
                ORDER BY id DESC LIMIT 1""",
            (int(conversation["id"]),),
        ).fetchone()
        if latest_sale is not None:
            tools = replace(
                tools, data={**tools.data, "sale": dict(latest_sale)}
            )
        sale = tools.data.get("sale")
        if isinstance(sale, dict):
            guard_context["sale"] = sale
            if sale.get("amount") is not None:
                # The confirmation may quote the sale total, not only the unit price.
                guard_context["quoted_prices"].append(sale["amount"])
        messages, _ = ContextBuilder(
            conn,
            conversation,
            context=legacy_context,
            evidence=_public_evidence(tools),
        ).build_with_turn(
            history,
            product=product,
            candidates=candidates,
            turn_text=text,
        )
        extra = (
            f"Movimiento decidido: {decision.move.value}. "
            f"Motivo: {decision.reason}. "
            f"Evidencia de este turno: {json.dumps(_public_evidence(tools), ensure_ascii=False, default=str)}. "
            "No afirmes nada que no esté en la evidencia; si falta un dato, "
            "dilo y ofrece verificarlo."
        )
        if understanding.missing_fields:
            extra += " Datos que faltan: " + ", ".join(understanding.missing_fields) + "."
        if decision.move == Move.LIST_PRODUCTS:
            extra += (
                " Lista los productos candidatos de la evidencia en una lista "
                "compacta, con nombre y precio exacto. No inventes productos ni "
                "precios."
            )
        send = model_gateway.chat_fn(
            conn, conversation_id=int(conversation["id"])
        )

        def _record(stage: str, reason: str) -> None:
            events.append_event(
                conn,
                int(conversation["id"]),
                "guardrail_violation",
                {"reason": reason, "stage": stage, "move": decision.move.value},
                actor="system",
            )

        escalated = isinstance(tools.data.get("escalation"), dict) or (
            "escalations.create" in tools.evidence
        )

        def _validate(candidate: str) -> tuple[bool, str]:
            ok, reason = guardrails.validate_reply(candidate, guard_context)
            if ok and not escalated and _promises_supplier(candidate):
                return False, "supplier_promise"
            return ok, reason

        reply = await llm.compose(
            messages,
            text,
            extra=extra,
            conversation_id=int(conversation["id"]),
            chat_fn=send,
        )
        ok, reason = _validate(reply)
        if ok:
            return reply
        _record("retry", reason)
        correction = (
            f"{extra}\n{prompts.GUARDRAIL_CORRECTION}\n"
            "No prometas consultar, verificar ni revisar con el proveedor o "
            "almacén si no hay una escalación creada. Responde con la evidencia "
            "disponible o pide el dato que falta."
        )
        reply = await llm.compose(
            messages,
            text,
            extra=correction,
            conversation_id=int(conversation["id"]),
            chat_fn=send,
        )
        ok, reason = _validate(reply)
        if ok:
            return reply
        _record("failed", reason)
        raise GuardrailViolation(reason)

    return compose


def build_adapters(conn, conversation, text: str, *, registry=None):
    """Bundle the three runtime hooks for a single turn."""
    return (
        build_understand(conn, conversation),
        build_tools(conn, conversation, registry=registry),
        build_compose(conn, conversation, text),
    )
