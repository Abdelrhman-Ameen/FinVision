import json
from decimal import Decimal
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient
from src.financial_import import mappings
from src.financial_import.app import app
from src.financial_import.preparation import (
    analyze_workbook,
    confirm_workbook,
    _scale,
    _date_value,
)
from src.financial_import.projections import TIERS, indicators
from src.financial_import.statements import FIELDS
from rag.company_context import retrieve_with_company, company_context
from profile_cases import SAMPLES, review, GOLD, reference_vector


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setattr(mappings, "_embedding_model", lambda: None)


@pytest.mark.parametrize("path", sorted(SAMPLES.rglob("*.xlsx")), ids=lambda p: p.stem)
def test_workbooks_end_to_end(path):
    client = TestClient(app)
    url = "/api/financial-statements/"
    resp = client.post(
        url + "prepare",
        params={"format": "xlsx", "filename": path.name},
        content=path.read_bytes(),
    )
    assert resp.status_code == 200, resp.text[:200]
    analysis = resp.json()
    assert len(analysis["statements"]) == 3
    res = client.post(url + "confirm-workbook", json=review(analysis))
    assert res.status_code == 200, res.text[:200]
    p = res.json()["profile"]
    assert len(p["sources"][0]["sheets"]) == 8 and not p["unmapped_fact_ids"]
    assert len(p["periods"]) == 3
    assert p["company"] == "Company " + path.name.split("_")[1]
    assert {r["basis"] for r in p["periods"]} == {"actual", "forecast", "opening"}
    for r in p["periods"]:
        assert not r["accounting_errors"]
        if r["basis"] != "actual":
            assert all("vector" not in t for t in r["research"]["tiers"].values())
    r = next(r for r in p["periods"] if r["basis"] == "actual")
    assert r["period_start"] == "2025-01-01" and r["period_end"] == "2025-12-31"
    assert len(r["amounts"]) >= 54
    assert r["research"]["tiers"]["2"]["vector"] == pytest.approx(
        reference_vector(p["company"]), rel=1e-11
    )
    assert not r["research"]["scoring_enabled"]
    tables = {t["kind"]: t["rows"] for t in p["schedules"]}
    assert {k: len(v) for k, v in tables.items()} == {
        "monthly_cash_flow": 24,
        "operations": 24,
        "scenarios": 9,
        "invoices": 196 if p["company"] == "Company C" else 172,
    }
    assert len({i["invoice_id"] for i in tables["invoices"]}) == len(tables["invoices"])
    assert len({i["month"] for i in tables["operations"]}) == 24
    flows = [i for i in tables["monthly_cash_flow"] if i["basis"] == "actual"]
    assert len(flows) == 12
    assert sum(Decimal(i["payroll"]) for i in flows) == pytest.approx(
        Decimal(r["amounts"]["payroll"])
    )
    assert len(r["fact_ids"]) >= 54
    library = Mock()
    context = retrieve_with_company(
        library,
        p,
        period_end="2025-12-31",
        currency="EGP",
        fields=["net_profit", "total_assets"],
        public_topic="working capital",
    )
    library.search.assert_called_once_with("working capital", "EGY")
    assert float(context["company"]["items"][0]["amount"]) == pytest.approx(
        GOLD[p["company"]][-1]
    )
    assert p["company"] not in json.dumps(context["company"])
    assert "sources" not in context["company"]


def simple():
    rows = [
        [
            "Period start",
            "Period end",
            "Basis",
            "Currency",
            "Scale",
            "Sales",
            "Net profit",
            "Special fee",
        ],
        ["2025-01-01", "2025-12-31", "actual", "EGP", "1,000,000", "١٠", "(٢)", "٥"],
    ]
    return review(
        analyze_workbook(
            [
                {"name": "Income statement", "rows": rows},
                {"name": "Notes", "rows": [["Private note"]]},
            ],
            "One.xlsx",
        )
    )


def test_unknown_fields_and_other_sheets_survive_without_reaching_rag():
    p = confirm_workbook(simple())["profile"]
    item = p["facts"][p["unmapped_fact_ids"][0]]
    assert (item["cell"], item["amount"], item["field"]) == ("H2", "5000000", None)
    assert p["sources"][0]["sheets"][1]["rows"] == [["Private note"]]
    assert p["periods"][0]["amounts"] == {"sales": "10000000", "net_profit": "-2000000"}
    with pytest.raises(ValueError):
        company_context(
            p, period_end="2025-12-31", currency="EGP", fields=["Special fee"]
        )


def test_ambiguous_periods_units_and_company_boundaries():
    assert _date_value("02/03/2025") is None
    assert _scale("1,000,000") == 1000000 and _scale("1000") == 1000
    data = simple()
    next(iter(data["periods"].values()))["period_start"] = "2026-01-01"
    with pytest.raises(ValueError):
        confirm_workbook(data)
    with pytest.raises(ValueError):
        analyze_workbook(
            [
                {
                    "name": "income statement",
                    "rows": [
                        ["Company", "Year", "Sales", "Net profit"],
                        ["A", "2025", "1", "2"],
                        ["B", "2025", "3", "4"],
                    ],
                }
            ],
            "firms.xlsx",
        )


def test_zero_denominators_different_sales_and_undefined_inputs():
    values, errors = indicators(
        {
            "total_assets": "100",
            "sales": "20",
            "total_sales": "30",
            "current_assets": "40",
            "short_term_liabilities": "0",
            "net_profit": "-10",
        }
    )
    assert values["X9"] == 0.2 and values["X36"] == 0.3 and values["X23"] == -0.5
    assert errors["X4"]["zero_denominator"] == "short_term_liabilities"
    assert "fixed_assets" in errors["X64"]["missing_fields"]
    assert len(values) + len(errors) == 64
    assert [len(tier) for tier in TIERS.values()] == [12, 25, 40, 52]
    assert len(FIELDS) >= 60


def test_over_sixty_fields_and_extra_value_in_one_csv():
    keys = list(FIELDS)
    csv = (
        "Period start,Period end,Basis,Currency,Scale,"
        + ",".join(keys)
        + ",Special fee\n"
    )
    csv += (
        "2025-01-01,2025-12-31,actual,EGP,1000,"
        + ",".join(str(i + 1) for i in range(len(keys)))
        + ",17\n"
    )
    client = TestClient(app)
    result = client.post(
        "/api/financial-statements/prepare?format=csv&filename=income.csv",
        content=csv.encode(),
    )
    result.raise_for_status()
    p = confirm_workbook(review(result.json()))["profile"]
    r = p["periods"][0]
    assert len(keys) > 60
    assert r["amounts"] == {k: str((i + 1) * 1000) for i, k in enumerate(keys)}
    assert len(p["unmapped_fact_ids"]) == 1 and p["facts"][-1]["amount"] == "17000"
    assert r["accounting_errors"] and "vector" not in r["research"]["tiers"]["2"]


def test_unconfirmed_ppe_and_cross_company_batch():
    from src.financial_import.readers import preview_sheet

    def read(company):
        path = next(SAMPLES.rglob(f"Company_{company}_Financials.xlsx"))
        return analyze_workbook(
            preview_sheet(path.read_bytes(), "xlsx", None)["sheets"], path.name
        )

    a = read("A")
    review_a = review(a)
    review_a["ppe_is_all_fixed_assets"] = False
    p = confirm_workbook(review_a)["profile"]
    actual = next(r for r in p["periods"] if r["basis"] == "actual")
    assert "fixed_assets" not in actual["amounts"]
    assert set(actual["research"]["tiers"]["2"]["unavailable"]) == {"X28", "X64"}
    assert (
        company_context(p, period_end="2025-12-31", currency="EGP", fields=["payroll"])[
            "items"
        ][0]["amount"]
        == "2234400"
    )
    a["statements"].extend(read("B")["statements"])
    with pytest.raises(ValueError, match="Company IDs"):
        confirm_workbook(review(a))


def test_private_retrieval_separates_unknown_and_recognized_values():
    from rag.company_context import lookup_company

    profile = confirm_workbook(simple())["profile"]

    def search(q):
        return lookup_company(
            profile=profile, period_end="2025-12-31", currency="EGP", question=q
        )

    assert search("Total sales")["status"] == "no_match"
    assert search("What is the special fee?")["unmapped"][0]["source"]["cell"] == "H2"
    assert search("Special fee")["status"] == "needs_mapping"
    assert search("كام صافي الربح؟")["items"][0]["amount"] == "-2000000"
    profile["periods"][0]["amounts"]["net_profit"] = "500"
    with pytest.raises(ValueError):
        search("Net profit")


def test_conflicts_prevent_private_retrieval_and_projection():
    d = simple()
    d["mappings"][d["analysis"]["statements"][0]["items"][-1]["id"]] = "sales"
    p = confirm_workbook(d)["profile"]
    r = p["periods"][0]
    assert r["conflicts"] == ["sales"] and "sales" not in r["amounts"]
    assert "conflicting_values" in r["research"]["blockers"]
    with pytest.raises(ValueError):
        company_context(p, period_end="2025-12-31", currency="EGP", fields=["sales"])


def test_dates_and_currencies_remain_separate():
    h = [
        "Period start",
        "Period end",
        "Basis",
        "Currency",
        "Scale",
        "Sales",
        "Net profit",
    ]
    rows = [
        h,
        ["2025-01-01", "2025-12-31", "actual", "EGP", "1", "70", "14"],
        ["2025-01-01", "2025-12-31", "actual", "USD", "1", "12", "4"],
        ["2025-02-01", "2025-12-31", "actual", "EGP", "1", "70", "14"],
    ]
    p = confirm_workbook(
        review(analyze_workbook([{"name": "Income", "rows": rows}], "Test.xlsx"))
    )["profile"]
    egp, usd = p["periods"]
    assert egp["alignment_conflict"] and not egp["research"]["indicators"]
    assert usd["currency"] == "USD" and usd["amounts"]["net_profit"] == "4"
