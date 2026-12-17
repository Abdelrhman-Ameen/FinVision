"""Explicit review assumptions for the repository's synthetic fixtures only."""

from math import log10
from pathlib import Path

from src.financial_import.readers import preview_sheet
from src.financial_import.preparation import analyze_workbook, confirm_workbook

SAMPLES = Path(__file__).resolve().parents[1] / "data" / "financial-examples"


def review(analysis):
    mappings = {}
    periods = {}
    for s in analysis["statements"]:
        for i in s["items"]:
            exact = [
                m["field"] for m in i["suggestions"] if m["method"] == "exact_alias"
            ]
            if len(exact) == 1:
                mappings[i["id"]] = exact[0]
        for p in s["periods"]:
            periods[p["id"]] = {
                "currency": p["currency"] or "EGP",
                "scale": p["scale"] or 1,
            }
    return {
        "analysis": analysis,
        "mappings": mappings,
        "periods": periods,
        "reviewed": True,
        "ppe_is_all_fixed_assets": True,
    }


def load_profile(path):
    sheets = preview_sheet(path.read_bytes(), "xlsx", None)["sheets"]
    return confirm_workbook(review(analyze_workbook(sheets, path.name)))["profile"]


# Manually transcribed statement totals, independent of label mapping or feature code.
# Assets, current assets, short/current liabilities, total liabilities, net PP&E,
# sales (= total sales for these examples only), profit. Units of EGP.
GOLD = {
    "Company A": (
        3191183.65,
        1384183.65,
        811299.89,
        999299.89,
        1807000,
        8770000,
        581883.76,
    ),
    "Company B": (
        8693867.99,
        5431867.99,
        1785913.20,
        3187913.20,
        3262000,
        19875000,
        -354045.21,
    ),
    "Company C": (
        4638344.37,
        4047344.37,
        952484.69,
        1084484.69,
        591000,
        11947571.50,
        1918859.68,
    ),
}


def reference_vector(company):
    a, c, liabilities, t, f, s, p = GOLD[company]
    w = c - liabilities
    return [
        log10(a),
        s / a,
        s / a,
        w / a,
        w,
        p / a,
        s / f,
        c / t,
        liabilities / a,
        w / f,
        p / s,
        t / a,
    ]
