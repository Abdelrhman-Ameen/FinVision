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


@pytest.mark.parametrize("amount,accepted", [("٢٥ ألف جنيه",True), ("٢٥ مليون جنيه",False),
                                              ("٢٥ ألف دولار",False), ("٢٥ جنيه",False)])
def test_user_amount_requires_exact_dimensions(amount, accepted):
    from rag.evidence_guard import check_block
    from rag.generation import AnswerBlock
    block = AnswerBlock(text=f"حسب الأرقام اللي ذكرتها، من ميزانيتك {amount} احسب مقدم المكان.", citations=[1])
    record = dict(text="Premises", origin="curated", kind="practice", regions=["GLOBAL"], finding_ar="المكان")
    assert bool(check_block(block, [record], "ميزانيتي ٢٥ ألف جنيه", "EGY", True)) == accepted


def test_reviewer_sees_identical_excerpt_and_tail():
    import asyncio
    import json
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    from rag.evidence_guard import review_grounding
    from rag.generation import AnswerBlock, Draft, evidence_context
    record = dict(title="study", text="x"*1770+" verified "+"x"*500, kind="study", locator="p.5")
    draft = Draft(status="answered", limitations="", blocks=[AnswerBlock(text="verified", citations=[1])])
    llm = SimpleNamespace(structured=AsyncMock(return_value='{"supported_blocks":[1]}'))
    asyncio.run(review_grounding(llm,draft,[record],"topic","topic",[],"EGY",lookup=True))
    seen = json.loads(llm.structured.await_args.args[1])["evidence"][0]["text"]
    assert "verified" in seen and seen == evidence_context([record])[0]["excerpt"]


def test_cpi_uses_matching_period_unit_and_publisher_and_expires():
    from datetime import date
    from rag.web_search import current_cpi
    r = dict(title="CPI Press Release March 2028", source="https://www.cbe.org.eg/news",
             published="2028-04-10", text="On an annual basis, urban headline CPI inflation recorded 8.1 percent in March 2028, compared with 7.2 percent in February 2028.")
    day = date(2028,4,17)
    assert "8.1%" in current_cpi([r], "inflation", False, day)[0]
    assert current_cpi([r], "inflation", False, date(2029,4,17)) is None
    assert current_cpi([r], "monthly inflation", False, day) is None
    assert current_cpi([dict(r, title="CPI Press Release April 2028")], "inflation", False, day) is None
    assert current_cpi([dict(r,source="https://example.org")], "inflation", False, day) is None


def test_metric_scope_and_web_projection():
    from rag.web_search import imf_projection_plan, public_projection
    assert imf_projection_plan("IMF GDP forecast Morocco 2094 in euros") == []
    assert imf_projection_plan("IMF nominal GDP growth Morocco 2094") == []
    assert imf_projection_plan("IMF GDP per person Morocco 2094") == [("MAR","2094","NGDPDPC")]
    assert len(imf_projection_plan("IMF Egypt GDP and its growth 2094")) == 2
    assert not public_projection("Egypt GDP 493728 dollars for PrivateShop")
    assert "PrivateShop" not in public_projection("World Bank Egypt PrivateShop GDP growth")
