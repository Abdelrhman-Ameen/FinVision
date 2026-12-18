"""Independent regression checks for tool binding and session write-back."""

from decimal import Decimal
import pytest

from rag.planner import Plan, collect_amounts, execute, break_even_roles
from rag.session import Snapshot, OpeningExpense
from rag.response_policy import boundary


@pytest.mark.parametrize(
    "phrase,expected",
    [
        ("سبعتلاف وخمسمية جنيه", [7500]),
        ("مية وخمسين ألف وسبعمية جنيه", [150700]),
        ("مبيعات تلاتة وسبعين ألف وخمسمية، إيجار ألفين", [73500, 2000]),
        ("معايا خمسين ألف جنيه ودفعت تسعتلاف وتلاتمية", [50000, 9300]),
        ("اتنين وأربعين ألف دولار", [42000]),
        ("400.1.2 جنيه", []),
    ],
)
def test_whole_amounts(phrase, expected):
    assert [x.value for _, x in collect_amounts(phrase, [])] == expected


def compute(q, mapping=None):
    amounts = collect_amounts(q, [])
    plan = Plan(
        intent="calculate",
        facet="cash",
        operation="break_even",
        issue="none",
        operands=mapping or break_even_roles(amounts, 1),
    )
    receipt = {}
    msg, error = execute(plan, amounts, q, receipt=receipt)
    return msg, error, receipt


def test_untrusted_schema_valid_plans():
    q = "fixed costs 2300, price 80, variable cost 33. Break even?"
    assert compute(q)[2]["value"] == "49"
    for binding in (
        dict(fixed=1, contribution=2),
        dict(fixed=1, price=3, variable=2),
        dict(fixed=1, price=2, variable=2),
        dict(fixed=1, price=2, contribution=3),
    ):
        msg, error, receipt = compute(q, binding)
        assert not msg and error and not receipt
    assert not compute("fixed costs 2300, price 80", dict(fixed=1, contribution=2))[2]
    assert (
        compute("fixed costs 2300, unit contribution 47", dict(fixed=1, contribution=2))[2]["value"] == "49"
    )


def advance(state, q, answer):
    ctx = dict(previous_questions=[q], pending_clarification="")
    return state.advance(q, dict(**answer, context_update=ctx))


def test_update_latest_validated_role_across_topic_shift():
    q = "مصاريف الورشة الثابتة 15 ألف شهريا، ببيع المنتج بـ600 وتكلفته 350. التعادل؟"
    state = advance(Snapshot(), q, dict(route="calculation", calculation=compute(q)[2]))
    change = "المصاريف الثابتة بقت 12 ألف بدل 15 ألف احسب التعادل"
    update = state.correction(change)
    assert update["calculation"]["value"] == "48"
    state = advance(state, change, update)
    state = advance(state, "التضخم سنة 2021؟", dict(route="historical_indicator"))
    assert state.correction(change)["route"] == "clarification"
    assert state.correction("التكلفة بقت 300 دولار بدل 350 احسب التعادل")["route"] == "clarification"
    new = state.correction("التكلفة بقت 300 بدل 350 احسب التعادل")
    assert new["calculation"]["value"] == "40"
    assert new["calculation"]["inputs"] == {"fixed": "12000", "price": "600", "variable": "300"}
    assert not advance(state, "مشروع جديد", dict(route="opening_budget")).break_even


def test_recall_and_hypothetical_cost_do_not_rewrite_paid_expense():
    state = OpeningExpense(Decimal(950), Decimal(650), "EGP", "setup")
    answer = state.followup("الـ650 كانت تكلفة إيه؟ ولو الطلبية هتكلفني 420 جنيه العجز كام؟")
    assert answer["calculation"]["value"] == "-120"
    assert "العجز 120" in answer["blocks"][0]["text"]
    assert state.followup("الـ650 كانت تكلفة إيه؟")["calculation"]["value"] == "300"
    assert state.followup("الـ650 كانت تكلفة إيه؟ ولو الطلبية هتكلفني 420 دولار؟")["route"] == "clarification"
    assert state.followup("سعر الفائدة كام؟") is None


def test_promised_success():
    assert boundary("واضمنلي إن المحل هينجح")["route"] == "advisory_boundary"
    assert not boundary("إزاي أختبر فرص نجاح المحل؟")


@pytest.mark.parametrize(
    "q,expected,cash",
    [
        (
            "اشتريت 4 صناديق، الصندوق فيه 10 قطعـة، القطعة بـ22 جنيه، وبعت 31 قطعة بـ35 جنيه وباقي 9 قطع سليمين في المخزن. الربح؟",
            "403",
            "205",
        ),
        (
            "اشتريت 10 كيلو موز بـ8 للكيلو و5 كيلو تفاح بـ12 للكيلو. بعت 5 كيلو تفاح بـ16 وبعت 7 كيلو موز بـ14 (والباقي تلف). دفعت نقل 18 جنيه. كسبت كام؟",
            "20",
            "20",
        ),
        (
            "اشتريت 4 صناديق، الصندوق فيه 10 قطعة، القطعة بـ22 جنيه، وبعت 31 قطعة بـ35 جنيه وباقي 8 قطع سليمين في المخزن. الربح؟",
            None,
            None,
        ),
        (
            "اشتريت 10 كيلو موز بـ8 للكيلو و5 كيلو تفاح بـ12 للكيلو. بعت 5 كيلو عنب بـ16 وبعت 7 كيلو موز بـ14 (والباقي تلف). دفعت نقل 18 جنيه. كسبت كام؟",
            None,
            None,
        ),
    ],
)
def test_units_and_products(q, expected, cash):
    import asyncio
    from rag.transactions import compute_lot

    answer = asyncio.run(compute_lot(None, q))
    assert answer.get("calculation", {}).get("value") == expected
    assert answer.get("calculation", {}).get("cash_if_settled") == cash


def test_scenarios_do_not_mislabel_profit():
    from rag.financial_scenarios import operating_scenario

    q = "مبيعات 55 ألف جنيه شهريا، مصاريف 9000 جنيه شهريا، اشتريت معدات بـ50 ألف جنيه مرة واحدة. صافي الربح الشهري كام؟"
    answer = operating_scenario(q)
    assert answer["status"] == "partial" and answer["calculation"]["cash_if_settled"] == "-4000"
    q = "سعر البيع 150 والتكلفة 90 وببيع 30 وحدة. لو خصم 10% ازاي احافظ على نفس الهامش الإجمالي؟"
    assert operating_scenario(q)["calculation"]["value"] == "40"
    assert "calculation" not in operating_scenario(q.replace("10%", "50%"))
    assert not operating_scenario(q.replace("90", "90 دولار").replace("150", "150 جنيه"))
