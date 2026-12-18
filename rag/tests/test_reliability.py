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
