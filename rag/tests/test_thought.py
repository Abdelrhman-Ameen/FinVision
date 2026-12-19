from decimal import Decimal
import random
from types import SimpleNamespace

import pytest

from rag.business import scenario_answer
from rag.expressions import validate
from rag.facts import extract_facts
from rag.financial_program import InvalidProgram
from rag.periods import calendar
from rag.session import Snapshot
from rag.thought import Steps, lower
from rag.reasoning import Binding, Request

REQUEST = SimpleNamespace(goals=[], bindings=[])


def test_matched_input_rates_and_loss_conservation():
    for n in [2, 5, 9]:
        q = f"{n} boxes each 27 EGP. Yield 7 units. Produced {n * 7} units. Waste 3 units. Sold {n * 7 - 3} units. Unit cost 8 EGP, price 23 EGP."
        facts = extract_facts(q)
        roles = ["quantity", "expense", "yield", "produced", "loss", "sold", "variable", "price"]
        p = SimpleNamespace(
            goals=[Request(kind="net", quote="")],
            bindings=[
                Binding(ref=f.span_id, role=r, base="boxes" if i < 2 else "units")
                for i, (f, r) in enumerate(zip(facts, roles))
            ],
        )
        expr = lower(proposal("s6*s8-s2-s4*s7"), facts, p)
        result = validate(expr, q, facts, p, False)
        assert int(result["outputs"]["result"]["value"]) == (n * 7 - 3) * 23 - n * 27 - n * 7 * 8
        with pytest.raises(InvalidProgram):
            validate("s6*s8-s1*s2-(s4-s5)*s7", q, facts, p, False)


def run(q):
    a = calendar(q, extract_facts(q))
    assert a
    expr = f"({a.total.span_id}-{a.advances[0].span_id})/{a.denominator.span_id}"
    return validate(expr, q, a.operands, REQUEST, False, a)


def test_random_period_distributions_and_session():
    rng = random.Random(5117)
    for unit, whole, n in [
        ("month", "annual", 12),
        ("quarter", "annual", 4),
        ("day", "weekly", 7),
        ("month", "quarterly", 3),
    ]:
        for _ in range(8):
            total = rng.randint(3010, 98000)
            paid = rng.randrange(150, total)
            index = rng.randint(2, n)
            q = f"{whole} payments {total} EGP including {paid} EGP in the first {unit}. Spread the balance equally. How much in {unit} {index}?"
            report = run(q)
            assert report["calendar"]["count"] == n - 1
            assert Decimal(report["outputs"]["result"]["value"]) == round(Decimal(total - paid) / (n - 1), 2)
            state = Snapshot().advance(
                q,
                dict(
                    scenario_answer(report),
                    context_update={"previous_questions": [q], "pending_clarification": ""},
                ),
            )
            assert state.period_result(f"{unit} 1?")["analysis"]["outputs"]["result"]["value"] == str(paid)
            assert not state.period_result(f"{unit} {n + 1}?")
            assert not state.period_result(f"profit in {unit} 2?")
            assert not Snapshot().period_result(f"{unit} 2?")
            assert not state.advance(
                "different topic",
                dict(
                    route="retrieval", context_update={"previous_questions": [], "pending_clarification": ""}
                ),
            ).allocation


def test_explicit_installments_override_implicit_count():
    q = "Annual payment 9450 EGP including 1050 EGP upfront. Spread the balance into 12 equal installments monthly. Month 1?"
    assert run(q)["outputs"]["result"]["value"] == "1750"


@pytest.mark.parametrize(
    "q",
    [
        "Annual cost 900 EGP including 920 EGP upfront. Spread the balance equally monthly.",
        "Annual rent 450 EUR including 13 USD upfront. Spread the balance equally monthly.",
        "Annual cost 1800 EGP including 900 EGP upfront. Spread the balance equally monthly. Month 15?",
        "Annual cost 1800 EGP including 900 EGP upfront. Spread the balance equally monthly with interest.",
    ],
)
def test_schedule_conflicts(q):
    with pytest.raises(InvalidProgram):
        calendar(q, extract_facts(q))


def proposal(*exprs):
    return Steps.model_validate(
        dict(
            status="compute",
            steps=[dict(var=f"term{i}", expr=e) for i, e in enumerate(exprs)],
            final_var=f"term{len(exprs) - 1}",
            final_unit="EGP",
        )
    )


def test_named_dag_and_source_grounding():
    facts = extract_facts("Received 725 EGP. Cost 177 EGP. 9% of revenue.")
    program = proposal("725", "term0 * 0.09", "term0 - term1 - 177")
    assert lower(program, facts, REQUEST) == "s1 - s1 * s3 - s2"
    for text in [
        "725 - 101",
        "term1 - 177",
        "725 ** 177",
        "725 / 0",
        "s1.__class__",
        "open(725)",
        "sum([725])",
        "-0.09",
        "725e0",
        "725 if 177 else 0",
    ]:
        with pytest.raises(ValueError):
            lower(proposal(text), facts, REQUEST)
    with pytest.raises(ValueError):
        lower(proposal("725", *(f"term{i}+term{i}" for i in range(20))), facts, REQUEST)
