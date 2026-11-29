"""Arithmetic must reject operands that have the wrong dimension."""

import pytest

from rag.planner import Plan, collect_amounts, execute


@pytest.mark.parametrize(("question", "operation", "operands", "message"), [
    ("الفرق بين 27000 جنيه و9 شهور كام؟", "difference", {"first": 1, "second": 2}, "المدة"),
    ("تكلفتي 2500 جنيه يوميًا و92000 جنيه شهريًا. اجمعهم.", "expense_total",
     {"first": 1, "second": 2}, "لفترات مختلفة"),
    ("أجمع 380 دولار و9000 جنيه؟", "expense_total", {"first": 1, "second": 2}, "بعملات مختلفة"),
    ("أجمع 500 جنيه و7 أقساط؟", "expense_total", {"first": 1, "second": 2}, "عدد الأقساط"),
    ("هقسط 54000 جنيه على 9 شهور، القسط كام؟", "installment", {"target": 1, "periods": 2}, "الفايدة والرسوم"),
])
def test_rejects_mismatched_or_incomplete_units(question, operation, operands, message):
    plan = Plan(intent="calculate", facet="general", operation=operation, issue="none", operands=operands)
    answer, clarification = execute(plan, collect_amounts(question, []), question)
    assert not answer
    assert message in clarification


@pytest.mark.parametrize("question", [
    "هقسط 54000 جنيه على 9 شهور من غير فايدة ومن غير رسوم. القسط كام؟",
    "إجمالي المبلغ المطلوب سداده 54000 جنيه على 9 أقساط متساوية. القسط كام؟",
])
def test_divides_a_confirmed_total_by_the_number_of_installments(question):
    plan = Plan(intent="calculate", facet="general", operation="installment",
                issue="none", operands={"target": 1, "periods": 2})
    answer, clarification = execute(plan, collect_amounts(question, []), question)
    assert "6,000 جنيه" in answer
    assert "54,000 ÷ 9" in answer
    assert not clarification


def test_revenue_minus_previously_supplied_expenses_is_a_new_net_calculation():
    question = "لو إيرادي 15 ألف دولار يبقى صافي الإيراد بعد المصروفات كام؟"
    plan = Plan(intent="calculate", facet="cash", operation="surplus", issue="none",
                operands={"income": 1, "cost": 2})
    answer, clarification = execute(plan, collect_amounts(question, ["مصروفاتي 10 آلاف دولار"]), question)
    assert "5,000 دولار" in answer
    assert not clarification


def test_previously_deducted_costs_are_not_subtracted_again():
    question = "صافي مكسب الفرع بعد المرتبات والإيجار 52 ألف، والمرتبات والإيجار 27 ألف، أخصمهم تاني؟"
    plan = Plan(intent="calculate", facet="cash", operation="surplus", issue="none",
                operands={"income": 1, "cost": 2})
    answer, clarification = execute(plan, collect_amounts(question, []), question)
    assert not answer
    assert "مرتين" in clarification
