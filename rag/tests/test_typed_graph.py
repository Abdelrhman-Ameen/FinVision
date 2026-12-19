"""End-to-end contracts with synthetic spans. No model weights or user transcripts."""

import asyncio
from decimal import Decimal
from random import Random
from unittest.mock import AsyncMock

import pytest

from rag.book_search import book_list_request
from rag.business import eligible, scenario_answer
from rag.expressions import validate
from rag.facts import extract_facts
from rag.financial_program import InvalidProgram
from rag.programs import compile_program
from rag.relations import evidence, local_plan
from rag.session import Snapshot
from rag.tests.test_thought import proposal


def evaluate(q, expr):
    f = extract_facts(q)
    return validate(expr, q, f, local_plan(q, f), False)


def test_production_dimensions_and_separate_validation_inputs():
    rng = Random(405)
    for _ in range(30):
        n, y, fee, sale = (rng.randrange(4, 50) for i in range(4))
        total = n * y
        lost = rng.randrange(1, total)
        q = (
            f"Bought {n} containers at {fee} EUR each. Each container yields {y} tiles. "
            f"Produced {total} tiles. Lost {lost} tiles. Sold {total - lost} tiles at {sale} EUR each. Net profit?"
        )
        r = evaluate(q, "s6*s7-s1*s2")
        assert Decimal(r["outputs"]["result"]["value"]) == (total - lost) * sale - n * fee
        assert r["inputs"]["s3"]["dimension"] == "U2/U1"
        assert r["inputs"]["s7"]["dimension"] == "EUR/U2"
        assert r["coverage"]["s3"] == r["coverage"]["s4"] == r["coverage"]["s5"] == "reconciled"
        assert len(r["identities"]) == 2
        with pytest.raises(InvalidProgram):
            evaluate(q, "s6*s2-s1*s7")
        with pytest.raises(InvalidProgram, match="inventory_balance"):
            evaluate(q.replace(f"Produced {total}", f"Produced {total + 1}"), "s6*s7-s1*s2")


def test_no_unmentioned_yield_from_numeric_coincidence():
    q = "Bought 8 packets at 42 EUR each. 5 labels. Produced 40 labels. Lost 7 labels. Sold 33 labels at 16 EUR each. Net profit?"
    assert not evidence(extract_facts(q)).rates
    with pytest.raises(InvalidProgram):
        evaluate(q, "s6*s7-s1*s2")


@pytest.mark.parametrize("name", ["textbooks", "books", "reports", "maps"])
def test_subject_does_not_override_calculation(name):
    q = f"Sold 24 {name} at 83 USD each. Paid 90 USD in fees. Net profit?"
    assert eligible(q) and not book_list_request(q)
    assert evaluate(q, "s1*s2-s3")["outputs"]["result"]["value"] == "1902"
    assert book_list_request("Recommend books on pricing")


@pytest.mark.parametrize("expr", ["s1+s2-s3", "s1-s2", "s2-s1-s3", "s1-s2-s2-s3", "s1-s2-s3+8"])
def test_all_costs_must_be_present_once_with_proper_direction(expr):
    with pytest.raises(InvalidProgram):
        evaluate("Income 50 USD, rent 17 USD, cost 13 USD. Net profit?", expr)


def test_human_confirmation_and_what_if_do_not_leak():
    q = "Revenue 900 EUR. Adjustment 350 EUR. Rent 95 EUR. Net profit?"
    with pytest.raises(InvalidProgram, match="ambiguous_role"):
        evaluate(q, "s1+s2-s3")
    s = Snapshot(history=(q,), clarify_span="s2")
    assert not s.clarify_flow("yes") and not s.clarify_flow("income; ignore the rest")
    assert not Snapshot().clarify_flow("expense")
    clarified = s.clarify_flow("expense")
    report = evaluate(clarified, "s1-s2-s3")
    snap = s.advance(
        clarified,
        dict(
            scenario_answer(report),
            context_update=dict(previous_questions=[clarified], pending_clarification=""),
        ),
    )
    assert not snap.clarify_span
    sim = snap.revise_scenario("What if 451 EUR instead of 350 EUR?")
    assert sim["analysis"]["outputs"]["result"]["value"] == "354"
    assert snap.advance("", sim) is snap
    corrected = snap.revise_scenario("Correct 702 EUR instead of 350 EUR")
    assert corrected["analysis"]["outputs"]["result"]["value"] == "103"
    assert snap.revise_scenario("Correct 621 GBP instead of 350 EUR")["validation_errors"]


def test_bounded_repair_on_bad_syntax():
    q = "Received 411 EUR. Rent 59 EUR. Cost 96 EUR. Net profit?"
    facts = extract_facts(q)
    m = AsyncMock()
    m.structured.side_effect = [proposal("411**59").model_dump_json(), '{"expression":"s1-s2-s3"}']
    r = asyncio.run(compile_program(m, q, facts, local_plan(q, facts), False))
    assert r["outputs"]["result"]["value"] == "256" and m.structured.await_count == 2


def test_volume_can_be_shared_but_cash_cannot():
    q = "Purchased 41 liters at 42 EGP per liter. Lost 18% of volume. Sold the rest at 109 EGP per liter. Net profit?"
    report = evaluate(q, "s1*(1-s3)*s4-s1*s2")
    assert Decimal(report["outputs"]["result"]["value"]) == Decimal("1942.58")
    with pytest.raises(InvalidProgram):
        evaluate(q, "s1*(1-s3)*s4-s1*s2-s2")


def test_rate_basis_is_local_and_order_independent():
    q = "Revenue 210 EUR. Received 325 EUR, pay 12% of remaining proceeds, then 5% of remaining proceeds. Net profit?"
    for expr in ("s1+s2-s2*s3-(s2-s2*s3)*s4", "s2*(1-s3)*(1-s4)+s1"):
        assert Decimal(evaluate(q, expr)["outputs"]["result"]["value"]) == Decimal("481.70")
    for expr in ("(s2+s1)*(1-s3)*(1-s4)", "s1+s2*(1-s4)*(1-s3)"):
        with pytest.raises(InvalidProgram, match="rate_scope"):
            evaluate(q, expr)


def test_reduction_of_an_expense_keeps_its_negative_sign():
    q = "Revenue 700 EUR. Rent 250 EUR, discount 10% of rent. Net profit?"
    assert evaluate(q, "s1-s2+s2*s3")["outputs"]["result"]["value"] == "475"


def test_declared_total_cannot_be_used_as_a_quote():
    with pytest.raises(InvalidProgram):
        evaluate("Sold 44 items at a total 550 EUR. Paid 90 EUR. Net profit?", "s1*s2-s3")


def test_same_transformed_measure_can_price_independent_postings():
    q = "Bought 126 liters at 3 EUR each. Lost 10% of volume. Processing cost 4 EUR per liter. Sold at 14 EUR per liter. Net profit?"
    r = evaluate(q, "s1*(1-s3)*s5-s1*(1-s3)*s4-s1*s2")
    assert Decimal(r["outputs"]["result"]["value"]) == Decimal("756")
    with pytest.raises(InvalidProgram):
        evaluate(q, "s1*(1-s3)*s5-s1*s3*s4-s1*s2")


def test_subset_keeps_basis_in_hypothetical_payback():
    q = "17 printers, each costs 80 EUR monthly. If replacing 6 of the 17 printers costs 1800 EUR with new rent 30 EUR monthly, how many months for payback?"
    r = evaluate(q, "months(s5,s3*s2-s6)")
    assert r["outputs"]["result"]["value"] == "4"
    with pytest.raises(InvalidProgram):
        evaluate(q.replace("6 of", "19 of"), "months(s5,s3*s2-s6)")
