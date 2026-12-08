"""V2 pure policy: behavior-tree priority and statechart transitions."""

import unittest

from cuadra.agent import behavior, policy
from cuadra.agent.contracts import Intent, Mode, Move, TurnContext, Understanding


def understanding(**overrides):
    values = {
        "intent": Intent.OTHER,
        "product_id": None,
        "quantity": None,
        "missing_fields": (),
        "objection": None,
        "is_question": False,
        "needs_evidence": False,
        "evidence": (),
        "rejected": False,
        "abusive": False,
        "confidence": 0.0,
    }
    values.update(overrides)
    return Understanding(**values)


class BehaviorTests(unittest.TestCase):
    def test_rejection_wins_over_everything(self):
        choice = behavior.select_move(
            TurnContext(mode=Mode.DISCOVERY),
            understanding(rejected=True, is_question=True, objection="precio"),
        )
        self.assertEqual(choice.move, Move.RESPECT_REJECTION)

    def test_abuse_and_complaint_go_to_handoff(self):
        self.assertEqual(
            behavior.select_move(TurnContext(), understanding(abusive=True)).move,
            Move.HANDOFF,
        )
        self.assertEqual(
            behavior.select_move(
                TurnContext(), understanding(intent=Intent.COMPLAINT)
            ).move,
            Move.HANDOFF,
        )

    def test_evidence_question_answers_only_with_evidence(self):
        no_evidence = behavior.select_move(
            TurnContext(),
            understanding(
                intent=Intent.PRICE,
                is_question=True,
                needs_evidence=True,
            ),
        )
        self.assertEqual(no_evidence.move, Move.HANDOFF)
        with_evidence = behavior.select_move(
            TurnContext(),
            understanding(
                intent=Intent.PRICE,
                is_question=True,
                needs_evidence=True,
                evidence=("catalog.price",),
            ),
        )
        self.assertEqual(with_evidence.move, Move.ANSWER_QUESTION)

    def test_objection_precedes_product_advance(self):
        choice = behavior.select_move(
            TurnContext(focus_product_id=1),
            understanding(intent=Intent.OBJECTION, objection="precio"),
        )
        self.assertEqual(choice.move, Move.HANDLE_OBJECTION)
        self.assertTrue(choice.needs_supplier)

    def test_unanswered_question_requires_supplier_but_complaint_does_not(self):
        question = behavior.select_move(
            TurnContext(),
            understanding(
                intent=Intent.PRICE,
                is_question=True,
                needs_evidence=True,
            ),
        )
        self.assertEqual(question.move, Move.HANDOFF)
        self.assertTrue(question.needs_supplier)

        complaint = behavior.select_move(
            TurnContext(),
            understanding(intent=Intent.COMPLAINT),
        )
        self.assertEqual(complaint.move, Move.HANDOFF)
        self.assertFalse(complaint.needs_supplier)

        decision = policy.decide(
            TurnContext(),
            understanding(
                intent=Intent.PRICE,
                is_question=True,
                needs_evidence=True,
            ),
        )
        self.assertTrue(decision.needs_supplier)

    def test_pending_offer_asks_for_missing_data_or_confirms(self):
        pending = {"product_id": 1, "quantity": 1}
        missing = behavior.select_move(
            TurnContext(pending_offer=pending),
            understanding(missing_fields=("zone", "address")),
        )
        self.assertEqual(missing.move, Move.ASK_DATA)

        confirm = behavior.select_move(
            TurnContext(pending_offer=pending),
            understanding(intent=Intent.BUY),
        )
        self.assertEqual(confirm.move, Move.CONFIRM_SALE)

        affirmative = behavior.select_move(
            TurnContext(pending_offer=pending),
            understanding(intent=Intent.OTHER, confirms=True),
        )
        self.assertEqual(affirmative.move, Move.CONFIRM_SALE)

    def test_list_request_lists_products(self):
        choice = behavior.select_move(
            TurnContext(),
            understanding(intent=Intent.STOCK, list_request=True),
        )
        self.assertEqual(choice.move, Move.LIST_PRODUCTS)

        decision = policy.decide(
            TurnContext(),
            understanding(intent=Intent.STOCK, list_request=True),
        )
        self.assertEqual(decision.mode_after, Mode.RECOMMENDATION)

    def test_pending_offer_switches_to_a_new_product(self):
        choice = behavior.select_move(
            TurnContext(
                pending_offer={"product_id": 1, "quantity": 1},
                focus_product_id=2,
            ),
            understanding(intent=Intent.BUY, product_query="ASUS"),
        )
        self.assertEqual(choice.move, Move.PROPOSE_OFFER)
        self.assertEqual(choice.reason, "customer switched product")

    def test_product_advances_to_offer_and_small_talk_falls_through(self):
        product = behavior.select_move(
            TurnContext(focus_product_id=1, catalog_ready=True),
            understanding(intent=Intent.BUY),
        )
        self.assertEqual(product.move, Move.PROPOSE_OFFER)
        small = behavior.select_move(
            TurnContext(), understanding(intent=Intent.SMALL_TALK)
        )
        self.assertEqual(small.move, Move.SMALL_TALK)

    def test_no_product_starts_discovery(self):
        choice = behavior.select_move(
            TurnContext(), understanding(intent=Intent.OTHER)
        )
        self.assertEqual(choice.move, Move.DISCOVER_NEED)


class PolicyTests(unittest.TestCase):
    def test_rejection_closes_the_sales_path(self):
        decision = policy.decide(
            TurnContext(mode=Mode.CLOSING),
            understanding(rejected=True),
        )
        self.assertEqual(decision.move, Move.RESPECT_REJECTION)
        self.assertEqual(decision.mode_after, Mode.HANDOFF)

    def test_objection_changes_mode(self):
        decision = policy.decide(
            TurnContext(mode=Mode.DISCOVERY),
            understanding(intent=Intent.OBJECTION, objection="precio"),
        )
        self.assertEqual(decision.move, Move.HANDLE_OBJECTION)
        self.assertEqual(decision.mode_after, Mode.OBJECTION)

    def test_question_keeps_the_current_mode(self):
        decision = policy.decide(
            TurnContext(mode=Mode.RECOMMENDATION),
            understanding(
                intent=Intent.SPEC,
                is_question=True,
                needs_evidence=True,
                evidence=("catalog.specs",),
            ),
        )
        self.assertEqual(decision.move, Move.ANSWER_QUESTION)
        self.assertEqual(decision.mode_after, Mode.RECOMMENDATION)

    def test_missing_data_and_confirmation_move_to_closing(self):
        pending = {"product_id": 1, "quantity": 1}
        ask = policy.decide(
            TurnContext(pending_offer=pending),
            understanding(missing_fields=("zone",)),
        )
        self.assertEqual(ask.move, Move.ASK_DATA)
        self.assertEqual(ask.mode_after, Mode.CLOSING)

        confirm = policy.decide(
            TurnContext(pending_offer=pending),
            understanding(intent=Intent.BUY),
        )
        self.assertEqual(confirm.move, Move.CONFIRM_SALE)
        self.assertEqual(confirm.mode_after, Mode.CLOSING)

    def test_offer_and_discovery_modes(self):
        offer = policy.decide(
            TurnContext(focus_product_id=1, catalog_ready=True),
            understanding(intent=Intent.BUY),
        )
        self.assertEqual(offer.move, Move.PROPOSE_OFFER)
        self.assertEqual(offer.mode_after, Mode.RECOMMENDATION)

        discovery = policy.decide(TurnContext(), understanding())
        self.assertEqual(discovery.move, Move.DISCOVER_NEED)
        self.assertEqual(discovery.mode_after, Mode.DISCOVERY)
