"""Arithmetic must reject operands that have the wrong dimension."""

import pytest

from rag.planner import Plan, collect_amounts, execute, explicit_sum


@pytest.mark.parametrize(("question", "expected", "unit"), [
    ("خمسة الاف + 4k +10", "9010", ""),
    ("10+ 4K + خمسة آلاف", "9010", ""),
    ("خمسة آلاف زائد ٤k زائد عشرة", "9010", ""),
    ("احسبلي ١٫٢٥k + ٧٥٠ + عشرة كام؟", "2010.00", ""),
    ("احسب سبعتلاف وخمسمية + ٣٠٠ + ٢٠٠ جنيه", "8000", "جنيه"),
    ("تلاتة وسبعين ألف + ١٬٠٠٠ + مية وخمسين ألف", "224000", ""),
    ("٤ + ٤ + ٤ + ٤ + ٤ = ؟", "20", ""),
    ("خمسة آلاف ونص + ١٠", "5510.0", ""),
    ("ألف وخمسمية + ميتين", "1700", ""),
    ("Calculate $1.25k plus USD 300 plus 20.75.", "1570.75", "USD"),
    ("0.001+0.002", "0.003", ""),
    ("-50 + 20 + 30", "0", ""),
    ("+".join(["1"] * 32), "32", ""),
])
def test_complete_sums_preserve_every_operand(question, expected, unit):
    receipt, answer = explicit_sum(question)
    assert receipt["value"] == expected
    assert receipt["unit"] == unit
    assert receipt["formula"] in answer
    assert receipt["inputs"].keys() == receipt["spans"].keys()
    if expected == "0.003":
        assert "0.003" in answer


@pytest.mark.parametrize("question", [
    "500 جنيه + 2 USD + 7", "$12 EGP + 30", "100 + 20%", "10 + + 20", "50 +",
    "500 جنيه + 7 أقساط", "5 + 3 months", "20 يوميا + 40 شهريا",
    "١,٥ + ٢", "1 + 55555555555555555555", "+".join(["1"] * 33),
])
def test_unsafe_sums_cannot_produce_verified_receipts(question):
    receipt, clarification = explicit_sum(question)
    assert receipt is None and clarification


@pytest.mark.parametrize("question", [
    "تكلفة ١٠ + ٢٠، أبيع بكام؟", "10 + 20? What is inflation?", "100 + 20 = 150",
    "5 + 3 * 8", "4k 10 30", "C++ training",
])
def test_sum_does_not_consume_other_intents(question):
    assert explicit_sum(question) is None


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
