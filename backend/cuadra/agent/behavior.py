"""Pure behavior tree for the next commercial move.

Priority order is intentional: safety first, then answer, objection, advance and
small talk. The tree never mutates state and never calls tools; it only selects
the move that the policy/runtime must execute or validate.
"""

from __future__ import annotations

from cuadra.agent.contracts import (
    Intent,
    Move,
    MoveChoice,
    TurnContext,
    Understanding,
)


def select_move(context: TurnContext, understanding: Understanding) -> MoveChoice:
    # Safety always wins.
    if understanding.rejected or understanding.intent == Intent.REJECTION:
        return MoveChoice(Move.RESPECT_REJECTION, "explicit rejection")
    if understanding.abusive:
        return MoveChoice(Move.HANDOFF, "abusive or unsafe message")
    if understanding.intent == Intent.COMPLAINT:
        return MoveChoice(Move.HANDOFF, "complaint needs an operator")

    if understanding.list_request and context.pending_offer is None:
        return MoveChoice(Move.LIST_PRODUCTS, "catalog listing")

    # Answer a direct question only when the runtime has evidence for it.
    if understanding.is_question:
        if understanding.needs_evidence and not understanding.evidence:
            return MoveChoice(
                Move.HANDOFF,
                "question requires evidence",
                needs_supplier=True,
            )
        return MoveChoice(
            Move.ANSWER_QUESTION,
            "direct question",
            understanding.evidence,
        )

    if understanding.objection is not None or understanding.intent == Intent.OBJECTION:
        return MoveChoice(
            Move.HANDLE_OBJECTION,
            "objection detected",
            needs_supplier=understanding.objection == "precio",
        )

    # Closing: an offer exists; collect data or ask for confirmation.
    if context.pending_offer is not None:
        pending_product_id = context.pending_offer.get("product_id")
        requested_product_id = understanding.product_id or context.focus_product_id
        if (
            pending_product_id is not None
            and requested_product_id is not None
            and int(pending_product_id) != int(requested_product_id)
        ):
            return MoveChoice(
                Move.PROPOSE_OFFER,
                "customer switched product",
                understanding.evidence,
            )
        if understanding.missing_fields:
            return MoveChoice(Move.ASK_DATA, "offer is missing delivery data")
        if understanding.intent == Intent.BUY or understanding.confirms:
            return MoveChoice(Move.CONFIRM_SALE, "customer confirmed the offer")
        return MoveChoice(Move.ASK_CLARIFY, "offer needs explicit confirmation")

    # Product identified: propose with evidence, otherwise recommend.
    product_id = understanding.product_id or context.focus_product_id
    if product_id is not None:
        if context.catalog_ready or understanding.evidence:
            return MoveChoice(
                Move.PROPOSE_OFFER,
                "product known with catalog evidence",
                understanding.evidence,
            )
        return MoveChoice(Move.RECOMMEND_PRODUCT, "product known but no evidence yet")

    if understanding.intent == Intent.SMALL_TALK:
        return MoveChoice(Move.SMALL_TALK, "small talk")

    return MoveChoice(Move.DISCOVER_NEED, "no product or closing context")
