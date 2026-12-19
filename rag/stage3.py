"""Trusted synthetic replacements for learning from reviewed failure types.

No fields from the report, retrieved documents or model are interpolated into training messages.
The registry is code-reviewed separately from report triage.
"""

from decimal import Decimal
import json

from .planner import Plan, ToolPlan, collect_amounts, execute, planning_prompt, tool_contract
from .table_answers import REVIEW_INSTRUCTIONS, review_prompt

# The expected amount is an independent regression oracle, never the model's label.
PLANS = {
    "surplus-ar": (
        "إيرادات الورشة ٥٨٠٠ جنيه والمصاريف ٢٣٠٠ جنيه. صافي الربح كام؟",
        "surplus",
        ("income", "cost"),
        "3500",
    ),
    "surplus-en": (
        "Expenses were 175 EGP and sales were 910 EGP. How much profit remains?",
        "surplus",
        ("cost", "income"),
        "735",
    ),
    "margin-ar": (
        "ببيع القطعة بـ ٨٠ جنيه وتكلفتها ٦٠ جنيه. هامش الربح كنسبة من سعر البيع كام؟",
        "margin",
        ("price", "variable"),
        "25",
    ),
    "margin-en": (
        "Unit cost is 39 EGP. Selling price is 60 EGP. What is the profit margin?",
        "margin",
        ("variable", "price"),
        "35",
    ),
    "growth-en": (
        "Sales rose from 160 EGP to 200 EGP. What was the growth rate?",
        "growth",
        ("old", "new"),
        "25",
    ),
    "growth-ar": ("المبيعات زادت من ٤٠٠ جنيه إلى ٥٢٠ جنيه. نسبة النمو كام؟", "growth", ("old", "new"), "30"),
    "discount-ar": (
        "سعر المنتج ٧٥٠ جنيه وعليه خصم ١٢٪. هدفع كام؟",
        "discounted_price",
        ("price", "rate"),
        "660",
    ),
    "discount-en": (
        "What is the final price after a 15% discount on 320 EGP?",
        "discounted_price",
        ("rate", "price"),
        "272",
    ),
}
# Fictional public report. Targets are decisions, never changing financial values.
REVIEWS = {
    "period-ar": (
        "إيرادات التشغيل السنوية لسنة 2027/28 كام؟",
        "Operating revenue",
        "Q4 FY 2027/2028",
        "wrong_period",
    ),
    "metric-ar": (
        "كام عدد الطلاب المقيدين للسنة المالية 2027/28؟",
        "Student capacity",
        "FY 2027/2028",
        "wrong_metric",
    ),
    "match-ar": ("عدد الطلاب المقيدين سنة 2027/28 كام؟", "Student enrolment", "FY 2027/2028", "match"),
    "period-en": (
        "What was Q4 operating revenue in FY 2027/28?",
        "Operating revenue",
        "FY 2027/2028",
        "wrong_period",
    ),
    "metric-en": (
        "What was student capacity in FY 2027/28?",
        "Student enrolment",
        "FY 2027/2028",
        "wrong_metric",
    ),
    "match-en": (
        "What was annual operating revenue in FY 2027/28?",
        "Operating revenue",
        "FY 2027/2028",
        "match",
    ),
}
REGISTRY = PLANS | REVIEWS


def eligible(case):
    if (
        case["consent"] != "training"
        or case.get("cause") != "reasoning"
        or not case["details"]
        or case["policy"] != 1
    ):
        return []
    route = case["route"]
    choices = []
    for name in REGISTRY:
        if not name.endswith("-" + case["details"]["language"]):
            continue
        if (
            route == "clarification"
            or (
                name in PLANS
                and route in {"calculation", "cash_plan", "calculation_and_retrieval", "opening_budget"}
            )
            or (name in REVIEWS and route == "public_table")
        ):
            choices.append(name)
    return sorted(choices)


def synthetic(name):
    if name in PLANS:
        question, operation, roles, expected = PLANS[name]
        amounts = collect_amounts(question, [])
        system, schema = tool_contract(amounts)
        prompt = planning_prompt(question, [], amounts)
        plan = ToolPlan(
            intent="calculate",
            operation=operation,
            facet="general",
            operands=list(roles),
            issue="none",
            deliverable="none",
        )
        allowed = schema["properties"]["operands"]["items"]["enum"]
        if len(amounts) != len(roles) or set(roles) - set(allowed):
            raise ValueError("Review template operands")
        receipt = {}
        target = plan.model_dump()
        bound = Plan(
            intent="calculate",
            operation=operation,
            facet="general",
            operands={role: i for i, role in enumerate(roles, 1)},
            issue="none",
        )
        _, clarification = execute(bound, amounts, question, receipt=receipt)
        if clarification or Decimal(receipt["value"]) != Decimal(expected):
            raise ValueError("Synthetic plan failed arithmetic replay")
    elif name in REVIEWS:
        question, metric, period, verdict = REVIEWS[name]
        system = REVIEW_INSTRUCTIONS
        unit = "EGP million" if metric == "Operating revenue" else "count"
        prompt = review_prompt(
            question,
            False,
            [
                dict(
                    metric=metric,
                    period=period,
                    headers=f"Synthetic | Education | {metric} · {period} · {unit}",
                    raw_value="64",
                    coordinate="synthetic:p1:t1:r2:c2",
                )
            ],
        )
        target = {
            "period_ok": verdict != "wrong_period",
            "metric_ok": verdict != "wrong_metric",
            "verdict": verdict,
        }
    else:
        raise ValueError("Unregistered template")
    return {
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": prompt},
            {"role": "assistant", "content": json.dumps(target, ensure_ascii=False)},
        ]
    }


def candidate(case, name):
    if name not in eligible(case):
        raise ValueError("No eligible synthetic example")
    return synthetic(name)
