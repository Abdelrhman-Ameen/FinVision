"""Tests for invariants rather than specific business names."""

import asyncio
from decimal import Decimal
from types import SimpleNamespace

import httpx
import pytest

from rag.accounting import ledger_goal
from rag.facts import extract_facts
from rag.financial_program import InvalidProgram
from rag.ledger import Ledger, Project, Derived
from rag.objectives import compound, TOPICS
from rag.expressions import validate, compile_expression
from rag.programs import execute, Spec, Step
from rag.reasoning import Binding, IntentPlan, Request
from rag.session import Snapshot


def plan(roles, goal="net", mode="reported"):
    return IntentPlan(
        project="",
        mode=mode,
        scope="current",
        goals=[Request(kind=goal, quote="")],
        bindings=[Binding(ref=f"s{i}", role=r, base="") for i, r in enumerate(roles, 1)],
    )


@pytest.mark.parametrize("n,price,cost,rent", [(5, 12, 13, 22), (13, 125, 25, 500), (2, 180, 65, 230)])
def test_variable_volume_shared_by_distinct_costs(n, price, cost, rent):
    q = f"{price} EGP per sale, {cost} EGP per unit, {n} units, overhead {rent} EGP"
    r = validate(
        "s1*s3-s2*s3-s4", q, extract_facts(q), plan(["price", "variable", "quantity", "fixed"]), False
    )
    assert Decimal(r["outputs"]["result"]["value"]) == (price - cost) * n - rent
    assert r["validation"] == "conditional"


@pytest.mark.parametrize("bad", ["s0", "t1", "s1", "5", "__import__"])
def test_reject_unbound_or_duplicate(bad):
    q = "Revenue 90 EGP expenses 14 EGP"
    with pytest.raises(InvalidProgram):
        execute(
            Spec(steps=[Step(op="sub", left="s1", right=bad)]),
            q,
            extract_facts(q),
            plan(["income", "expense"]).bindings,
        )


def test_invalid_rate_order_and_unaccounted_inputs():
    q = "Revenue 810 EGP. 10% of gross, 20% after deductions, 100 EGP cost"
    facts = extract_facts(q)
    request = plan(["income", "rate", "rate", "expense"])
    with pytest.raises(InvalidProgram, match="net_base"):
        validate("s1*(1-s3)*(1-s2)-s4", q, facts, request, False)
    result = validate("s1*(1-s2)*(1-s3)-s4", q, facts, request, False)
    assert Decimal(result["outputs"]["result"]["value"]) == Decimal("483.2")
    with pytest.raises(InvalidProgram, match="unused_operand"):
        execute(
            Spec(steps=[Step(op="sub", left="s1", right="s4")]),
            q,
            facts,
            plan(["income", "rate", "rate", "expense"]).bindings,
        )


def test_transitive_invalidation_on_revision():
    from rag.ledger import Entry

    e = Entry("a", "price", Decimal(5), "EGP", "unknown", "item", 1, "s1")
    project = Project(
        "one", (e,), (Derived("b", "10", ("a",)), Derived("c", "12", ("b",)), Derived("d", "4", ("x",)))
    )
    updated = project.revise({"price": Entry("a2", "price", Decimal(7), "EGP", "unknown", "item", 2, "s2")})
    assert [r.key for r in updated.results] == ["d"]
    assert updated.entries[0].status == "superseded"
    assert Ledger().save(project).save(Project("two")).current.active == {}


def test_partial_statement_then_complete_then_simulate():
    def run(q, roles, ledger, mode="reported"):
        return ledger_goal(q, plan(roles, mode=mode), extract_facts(q), ledger)

    partial, ledger = run("Revenue 1210 EGP, how much profit?", ["income"], Ledger())
    assert partial["missing_inputs"] and ledger.current.pending_kind == "net"
    ambiguous = "Sales 2110 EGP. What is my net income?"
    _, pending = ledger_goal(ambiguous, plan(["income"], "calculate"), extract_facts(ambiguous), Ledger())
    assert pending.current.pending_kind == "net"
    bare, _ = run("201 EGP", ["unknown"], ledger)
    assert bare["calculation"]["value"] == "1009"
    complete, ledger = run("Expenses 201 EGP", ["expense"], ledger)
    assert complete["calculation"]["value"] == "1009"
    simulated, unchanged = run(
        "Assume revenue 1500 EGP. How much profit?", ["income"], ledger, "hypothetical"
    )
    assert simulated["scenario_only"] and unchanged == ledger
    snapshot = Snapshot(ledger=ledger)
    assert (
        snapshot.advance("Assume another branch", dict(simulated, context_update={}), ledger=unchanged)
        is snapshot
    )


def test_compound_privacy_and_partial_failure():
    sent = []

    async def capture(request):
        sent.append(request.content.decode())
        return httpx.Response(503)

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(capture)) as client:
            cfg = SimpleNamespace(web_search="exa", ollama_search_key="")
            deps = SimpleNamespace(config=cfg, web_client=client)
            b = await compound(
                "Client-SECRET invested 9230 EGP at 5% annual return. Compare with latest inflation in Egypt.",
                deps,
                "EGY",
            )
            assert b["status"] == "partial" and Decimal(b["calculation"]["value"]) == Decimal("461.5")
            assert [g["status"] for g in b["goals"]] == ["answered", "unresolved", "unresolved"]
            assert len(sent) == 1 and TOPICS["cpi"].query in sent[0]
            assert all(s not in sent[0] for s in ("SECRET", "9230", "5%"))
            cfg.web_search = "off"
            b = await compound("Latest inflation and policy rate in Egypt?", deps, "EGY")
            assert len(b["goals"]) == 2 and b["status"] == "insufficient" and len(sent) == 1

    asyncio.run(run())


def test_untrusted_roles_do_not_authorize_operations():
    q = "Cost 2 USD, revenue 3 EGP"
    for roles in (["expense", "income"], ["unknown", "income"]):
        with pytest.raises(InvalidProgram):
            validate("s2-s1", q, extract_facts(q), plan(roles), False)


@pytest.mark.parametrize(
    "expression",
    [
        "s1**s2",
        "-s1",
        "s1+27",
        "s1*(1+2)",
        "s1.s2",
        "s1[0]",
        "s3+s2",
        "f(s1,s2)",
        "1-s1",
        "s1;print()",
        "s1+" * 34 + "s2",
    ],
)
def test_closed_arithmetic_grammar(expression):
    with pytest.raises(InvalidProgram):
        compile_expression(expression, {"s1", "s2"})


def test_reject_unknown_project_for_correction_and_forget_dependent_outputs():
    from rag.ledger import replacement_roles

    q = "fixed costs 700 EGP, contribution 14 EGP. How many units to break even?"
    _, ledger = ledger_goal(q, plan(["fixed", "contribution"], "break_even"), extract_facts(q), Ledger())
    with pytest.raises(ValueError):
        replacement_roles(ledger.current, extract_facts("fixed costs 980 EGP instead of 650 EGP"))
    q = "fixed costs 980 EGP instead of 700 EGP, break even?"
    out, ledger = ledger_goal(
        q, plan(["fixed", "prior"], "break_even", "correction"), extract_facts(q), ledger
    )
    assert out["calculation"]["value"] == "70"
    assert [r.value for r in ledger.current.results] == ["70"]
    assert ledger.current.entries[0].status == "superseded"


def test_retry_cannot_override_private_context():
    from rag.web_workflow import search_public

    async def run():
        state = dict(
            raw_question="private company records",
            ledger=Ledger((Project("local"),)),
            search=SimpleNamespace(query=TOPICS["policy"].query),
            public_context=TOPICS["policy"],
            alternate="Egypt inflation 2022",
            local_answer={"status": "partial"},
        )
        assert await search_public(state, SimpleNamespace(context=SimpleNamespace(config=None))) == {
            "answer": state["local_answer"]
        }

    asyncio.run(run())


@pytest.mark.parametrize(
    "basis", ["of gross sales", "of selling price", "من سعر البيع", "من إجمالي المبيعات"]
)
def test_rates_do_not_move_across_expenses(basis):
    q = f"Price 87 EGP. Input cost 21 EGP. Fee 5% {basis}."
    f = extract_facts(q)
    roles = plan(["price", "variable", "rate"], "calculate")
    with pytest.raises(InvalidProgram, match="gross_base"):
        validate("(s1-s2)*(1-s3)", q, f, roles, False)
    assert Decimal(validate("s1*(1-s3)-s2", q, f, roles, False)["outputs"]["result"]["value"]) == Decimal(
        "61.65"
    )


def test_fx_requires_directional_evidence_and_distinct_currency():
    for unit in ["EUR", "USD"]:
        q = f"Revenue 23 EUR. Exchange rate for {unit} 43 EGP. Expenses 45 EGP"
        f = extract_facts(q)
        p = plan(["income", "exchange", "expense"])
        if unit == "EUR":
            for expr in ["fx(s1,s2)-s3", "s2*s1-s3"]:
                assert validate(expr, q, f, p, False)["outputs"]["result"]["value"] == "944"
        else:
            with pytest.raises(InvalidProgram, match="fx_basis"):
                validate("fx(s1,s2)-s3", q, f, p, False)


def test_multiple_project_scope_and_unknown_reference():
    p = plan([])
    ledger = Ledger()
    first = ledger.select("عندي وكالة تصميم، المصاريف الشهرية", p)
    assert first.name
    ledger = ledger.save(first).save(Project("مكتب ترجمة"))
    assert ledger.select("ارجع لوكالة التصميم", p) == first
    with pytest.raises(ValueError, match="project_conflict"):
        ledger.select("وكالة التصميم ومكتب الترجمة", p)
    assert not Ledger().select("عندي مبيعات، وعايز احسبها", p).name


def test_randomized_arithmetic_trees():
    """Independent oracle. Vary tree shape, depth, signs, rates and quantity reuse."""
    import random

    rng = random.Random(487101)
    for _ in range(180):
        rows, roles = [], []

        def operand(value, role):
            roles.append(role)
            unit = {"quantity": "units", "rate": "% of sales"}.get(role, "EGP")
            rows.append(f"{value} {unit}")
            return f"s{len(rows)}"

        expected = Decimal(0)
        terms = []
        for _ in range(rng.randint(1, 4)):
            price, cost, volume, rate = [rng.randrange(1, b) for b in (450, 190, 49, 22)]
            p = operand(price, "price")
            c = operand(cost, "variable")
            v = operand(volume, "quantity")
            r = operand(rate, "rate")
            expected += Decimal(price * volume * (100 - rate)) / 100 - Decimal(cost * volume)
            terms.append(rng.choice([f"({p}*(1-{r})-{c})*{v}", f"({p}*{v}*(1-{r})-{v}*{c})"]))
        rng.shuffle(terms)
        overhead = rng.randint(10, 14000)
        expr = "+".join(terms) + "-" + operand(overhead, "fixed")
        q = ". ".join(rows)
        result = validate(expr, q, extract_facts(q), plan(roles), False)
        assert Decimal(result["outputs"]["result"]["value"]) == expected - overhead
        assert result["currency"] == "EGP"


def test_factorization_never_licenses_repeated_money():
    q = "Revenue 285 EGP. Expense 26 EGP. Commission 10% of revenue."
    p = plan(["income", "expense", "rate"])
    f = extract_facts(q)
    for expr in ["s1-s2-s1*s3", "s1*(1-s3)-s2", "s1-s3*s1-s2"]:
        assert validate(expr, q, f, p, False)["outputs"]["result"]["value"] == "230.5"
    with pytest.raises(InvalidProgram):
        validate("s1+s1-s2-s1*s3", q, f, p, False)
    with pytest.raises(InvalidProgram):
        validate("s1-s2-s2*s3", q, f, p, False)


@pytest.mark.parametrize(
    "q",
    [
        "Office rent 371 EGP. Revenue 9450 EGP less 8% of proceeds.",
        "مصروف عام 371 جنيه. الدخل 9450 جنيه وعمولة 8% من الحصيلة.",
    ],
)
def test_unrelated_cost_cannot_change_the_revenue_base(q):
    f = extract_facts(q)
    p = plan(["expense", "income", "rate"])
    with pytest.raises(InvalidProgram, match="rate_scope"):
        validate("(s2-s1)*(1-s3)", q, f, p, False)
    assert validate("s2*(1-s3)-s1", q, f, p, False)["outputs"]["result"]["value"] == "8323"
