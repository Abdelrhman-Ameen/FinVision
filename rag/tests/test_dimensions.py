"""Dimension invariants independent of model prompts and line of business."""

from decimal import Decimal
import asyncio
from unittest.mock import AsyncMock
import pytest
from rag.expressions import validate
from rag.facts import extract_facts
from rag.financial_program import InvalidProgram
from rag.planner import named_currencies
from rag.periods import calendar
from rag.tests.test_semantic_contract import plan
from rag.tests.test_thought import run, proposal
from rag.programs import compile_program


@pytest.mark.parametrize("original,rewritten", [("34-9-6", "s1+s2-s3"), ("34-(6+9)", "s1-s3+s2")])
def test_conflicting_economic_roles_cannot_self_confirm(original, rewritten):
    q = "34 EUR, 9 EUR, 6 EUR. Net?"
    model = AsyncMock()
    model.structured.side_effect = [
        proposal(original).model_dump_json(),
        '{"expression":"' + rewritten + '"}',
    ]
    with pytest.raises(InvalidProgram, match="direction"):
        asyncio.run(compile_program(model, q, extract_facts(q), plan(["income", "income", "expense"]), False))
    model.structured.assert_awaited_once()


def check(q, roles, expr):
    r = validate(expr, q, extract_facts(q), plan(roles, goal="calculate"), False)
    return Decimal(r["outputs"]["result"]["value"])


@pytest.mark.parametrize("q", ["شهرين", "أسبوعان", "يومين", "سنتين"])
def test_duration_duals(q):
    (f,) = extract_facts(q)
    assert f.role == "duration" and f.value == 2


def test_dual_boundaries():
    assert not extract_facts("عاملين إيه؟ فرحان بالتأمين")
    assert [f.value for f in extract_facts("3 مليون ثم مليونين جنيه")] == [3000000, 2000000]
    assert len(extract_facts("2 شهرين")) == 1
    assert extract_facts("سنة 2024")[0].role != "index"


@pytest.mark.parametrize("term", ["جنيه إسترليني", "جنيه   بريطاني", "GBP", "pounds sterling"])
def test_currency_identity(term):
    q = f"£77 + 42 {term}"
    assert named_currencies(q) == {"GBP"}
    assert all(f.currency == "GBP" for f in extract_facts(q))
    assert named_currencies("الجنيه الإسترليني مقابل الجنيه المصري") == {"EGP", "GBP"}
    with pytest.raises(InvalidProgram, match="currency"):
        check(q + " + 8 جنيه مصري", ["income"] * 3, "s1+s2+s3")


def test_subset_needs_unique_antecedent_and_valid_bounds():
    q = "11 workers. Selected 7 out of 11. Pay 22 EGP per item."
    assert check(q, ["quantity", "quantity", "context", "price"], "s2*s4") == 154
    with pytest.raises(InvalidProgram):
        check(q.replace("7 out", "12 out"), ["quantity", "quantity", "context", "price"], "s2*s4")
    for text in ["11 workers and " + q, q.replace("11. Pay", "11 customers. Pay")]:
        assert not any(f.role == "alias" for f in extract_facts(text))
    assert check("37 GBP, 13 GBP, 13 GBP", ["income", "expense", "expense"], "s1-s2-s3") == 11


def test_percentage_grouping_and_bases():
    for x in range(4, 53, 7):
        q = f"Revenue 3700 EGP. Fee {x}% of gross sales. Share 19% of fee."
        roles = ["income", "rate", "rate"]
        for expr in ["s1*(s2*s3)", "s2*s3*s1", "s1*s2*s3"]:
            assert check(q, roles, expr) == Decimal(3700 * x * 19) / 10000
        with pytest.raises(InvalidProgram, match="gross_base"):
            check(q, roles, "s1*s3*s2")


def test_scaled_quantities_are_typed():
    roles = ["quantity", "rate", "income"]
    q = "85 meters, 30% waste. Price 6 EGP per meter"
    assert check(q, roles, "s1*(1-s2)*s3") == 357
    for other in [
        q.replace("meters", "units"),
        q.replace("per meter", "per liter"),
        q.replace("meters", "days"),
    ]:
        with pytest.raises(InvalidProgram):
            check(other, roles, "s1*(1-s2)*s3")


def test_arabic_aggregate_duration_and_ambiguous_followup():
    from rag.periods import lookup

    q = "خلال أول أسبوعين دفعت 600 جنيه، إجمالي 4800 جنيه خلال 9 أسابيع، والباقي بالتساوي"
    result = run(q)
    assert result["calendar"]["count"] == 7
    assert lookup(result, "الأسبوع 1") is None
    assert Decimal(lookup(result, "الأسبوع 8")["outputs"]["result"]["value"]) == 600


@pytest.mark.parametrize("unit", ["week", "month", "day", "year"])
def test_period_bounds(unit):
    for n, k in [(5, 3), (13, 5), (29, 11)]:
        q = f"Budget 5200 EGP for {n} {unit}s, paid 1600 EGP in the first {k} {unit}s. Spread remaining budget equally. Payment in {unit} "
        assert run(q + str(n))["calendar"]["count"] == n - k
        for i in [0, k, n + 1]:
            with pytest.raises(InvalidProgram):
                calendar(q + str(i), extract_facts(q + str(i)))
