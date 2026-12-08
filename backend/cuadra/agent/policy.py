"""Pure statechart and decision wrapper for v2."""

from __future__ import annotations

from cuadra.agent import behavior
from cuadra.agent.contracts import Decision, Mode, Move, TurnContext, Understanding


def next_mode(context: TurnContext, move: Move) -> Mode:
    if move in (Move.HANDOFF, Move.RESPECT_REJECTION):
        return Mode.HANDOFF
    if move == Move.HANDLE_OBJECTION:
        return Mode.OBJECTION
    if move in (Move.ASK_DATA, Move.CONFIRM_SALE):
        return Mode.CLOSING
    if move in (Move.PROPOSE_OFFER, Move.RECOMMEND_PRODUCT, Move.LIST_PRODUCTS):
        return Mode.RECOMMENDATION
    if move == Move.DISCOVER_NEED:
        return Mode.DISCOVERY
    return context.mode


def decide(context: TurnContext, understanding: Understanding) -> Decision:
    choice = behavior.select_move(context, understanding)
    return Decision(
        mode_before=context.mode,
        mode_after=next_mode(context, choice.move),
        move=choice.move,
        reason=choice.reason,
        evidence=choice.evidence,
        needs_supplier=choice.needs_supplier,
    )
