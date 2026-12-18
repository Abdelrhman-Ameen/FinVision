"""Behavioral regression tests. Keep example vocabulary out of production logic."""
import pytest

from rag.planner import collect_amounts
from rag.tests.decisions.score import score


@pytest.mark.parametrize("text, expected", [
    ("تسعة وستين ألف جنيه", 69000), ("تسعه و ستين الف جنيه", 69000),
    ("٦٩٬٠٠٠ جنيه", 69000), ("69.25 ألف جنيه", 69250),
    ("اثنين واربعين مليون دولار", 42000000), ("خمسة وسبعون ألف جنيه", 75000),
    ("٢٥,٥ ألف جنيه", None), ("14,23,000 جنيه", None),
])
def test_money_span(text, expected):
    values = collect_amounts(text, [])
    assert [a.value for _, a in values] == ([] if expected is None else [expected])


@pytest.mark.parametrize("text", ["profit is 90, not 140", "140 units left", "المصروف 140 جنيه"])
def test_untyped_numeric_mention_is_not_a_pass(text):
    row = dict(http=200, kind="calc", expected="140", result={
        "route": "calculation", "blocks": [{"text": text}], "status": "answered"})
    assert score(row) == "unverified"


def test_snapshots_do_not_confuse_roles_or_share_sessions():
    from decimal import Decimal
    from rag.session import Sessions, Snapshot, OpeningExpense

    store = Sessions(limit=2)
    a, b = [store.put(Snapshot(expense=OpeningExpense(Decimal(1700), Decimal(600), "EGP", role)))
            for role in ("setup", "inventory")]
    assert store.get(a).expense.calculation()["inputs"]["setup"] == "600"
    assert store.get(b).expense.calculation()["inputs"]["inventory"] == "600"
    assert store.get(a).expense.recall("What is my balance?")
    assert store.get(a).expense.recall("How much is a new machine?") is None
    store.put(Snapshot())
    assert store.get(a) is None and store.get(b) and store.get("untrusted") is None
    expired = Sessions(ttl=-1)
    assert expired.get(expired.put(Snapshot())) is None


@pytest.mark.parametrize("fate, sold, ok", [
    ("discarded", "8", True), ("retained", "8", False), ("unknown", "8", False),
    ("discarded", "11", False), ("mixed", "8", False),
])
def test_lot_conservation_and_expense_basis(fate, sold, ok):
    from rag.transactions import Lot, evaluate_lot

    q = "I bought 10 items at 7 USD each. I sold 8 at 9 each. The remainder was discarded. Freight cost 6."
    lot = Lot(purchased="10", purchase_unit_price="7", sold=sold, sale_unit_price="9",
              expenses=["6"], capital=[], stock_clause=3, disposition=fate,
              pricing="both_per_unit", compatible_units=True)
    amounts = [a for _,a in collect_amounts(q, [])]
    result = evaluate_lot(lot, amounts, q)
    assert (result["status"] == "answered") is ok
    if ok:
        assert result["calculation"]["value"] == "-4"
        assert result["calculation"]["currency"] == "USD"
    assert evaluate_lot(lot.model_copy(update={"expenses": []}), amounts, q)["status"] == "insufficient"
