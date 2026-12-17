"""Versioned research projections. Never predict company risk from uploaded data."""

from datetime import date
from decimal import Decimal, localcontext
import json
import math
from pathlib import Path

from .statements import FIELDS, calculate_features

MANIFEST = json.loads(Path(__file__).with_name("tiers.json").read_text())
TIERS = MANIFEST["tiers"]

# Explicit formulas, not executable strings read from spreadsheets or manifests.
# The original 13 attributes are retained for backwards compatibility.
FORMULAS = {
    8: ("book_equity total_liabilities", lambda e, t: e / t),
    35: ("profit_on_sales total_assets", lambda p, a: p / a),
    37: ("current_assets inventory long_term_liabilities", lambda c, i, t: (c - i) / t),
    38: ("constant_capital total_assets", lambda c, a: c / a),
    39: ("profit_on_sales sales", lambda p, s: p / s),
    43: ("receivables inventory sales", lambda r, i, s: (r + i) * 365 / s),
    48: ("ebitda total_assets", lambda e, a: e / a),
    49: ("ebitda sales", lambda e, s: e / s),
    54: ("constant_capital fixed_assets", lambda c, f: c / f),
    5: (
        "cash_balance short_term_securities receivables short_term_liabilities total_operating_expenses depreciation",
        lambda c, s, r, liabilities, o, d: (c + s + r - liabilities) * 365 / (o - d),
    ),
    6: ("retained_earnings total_assets", lambda r, a: r / a),
    11: (
        "gross_profit extraordinary_items financial_expenses total_assets",
        lambda g, e, f, a: (g + e + f) / a,
    ),
    12: ("gross_profit short_term_liabilities", lambda g, liabilities: g / liabilities),
    13: ("gross_profit depreciation sales", lambda g, d, s: (g + d) / s),
    14: ("gross_profit interest_expense total_assets", lambda g, i, a: (g + i) / a),
    15: (
        "total_liabilities gross_profit depreciation",
        lambda liabilities, g, d: liabilities * 365 / (g + d),
    ),
    16: (
        "gross_profit depreciation total_liabilities",
        lambda g, d, liabilities: (g + d) / liabilities,
    ),
    17: ("total_assets total_liabilities", lambda a, liabilities: a / liabilities),
    18: ("gross_profit total_assets", lambda g, a: g / a),
    19: ("gross_profit sales", lambda g, s: g / s),
    20: ("inventory sales", lambda i, s: i * 365 / s),
    22: ("operating_profit total_assets", lambda p, a: p / a),
    25: ("equity share_capital total_assets", lambda e, c, a: (e - c) / a),
    26: (
        "net_profit depreciation total_liabilities",
        lambda p, d, liabilities: (p + d) / liabilities,
    ),
    27: ("operating_profit financial_expenses", lambda p, f: p / f),
    28: (
        "current_assets short_term_liabilities fixed_assets",
        lambda c, liabilities, f: (c - liabilities) / f,
    ),
    29: ("total_assets", lambda a: a.log10()),
    30: (
        "total_liabilities cash_balance sales",
        lambda liabilities, c, s: (liabilities - c) / s,
    ),
    31: ("gross_profit interest_expense sales", lambda g, i, s: (g + i) / s),
    32: (
        "short_term_liabilities cost_of_products_sold",
        lambda liabilities, c: liabilities * 365 / c,
    ),
    33: (
        "total_operating_expenses short_term_liabilities",
        lambda o, liabilities: o / liabilities,
    ),
    34: (
        "total_operating_expenses total_liabilities",
        lambda o, liabilities: o / liabilities,
    ),
    36: ("total_sales total_assets", lambda s, a: s / a),
    41: (
        "total_liabilities operating_profit depreciation",
        lambda liabilities, p, d: liabilities * 365 / ((p + d) * 12),
    ),
    42: ("operating_profit sales", lambda p, s: p / s),
    44: ("receivables sales", lambda r, s: r * 365 / s),
    45: ("net_profit inventory", lambda p, i: p / i),
    47: ("inventory cost_of_products_sold", lambda i, c: i * 365 / c),
    50: ("current_assets total_liabilities", lambda c, liabilities: c / liabilities),
    52: (
        "short_term_liabilities cost_of_products_sold",
        lambda liabilities, c: liabilities * 365 / c,
    ),
    53: ("equity fixed_assets", lambda e, f: e / f),
    55: (
        "current_assets short_term_liabilities",
        lambda c, liabilities: c - liabilities,
    ),
    56: ("sales cost_of_products_sold", lambda s, c: (s - c) / s),
    57: (
        "current_assets inventory short_term_liabilities sales gross_profit depreciation",
        lambda c, i, liabilities, s, g, d: (c - i - liabilities) / (s - g - d),
    ),
    59: ("long_term_liabilities equity", lambda liabilities, e: liabilities / e),
    60: ("sales inventory", lambda s, i: s / i),
    61: ("sales receivables", lambda s, r: s / r),
    62: ("short_term_liabilities sales", lambda liabilities, s: liabilities * 365 / s),
    64: ("sales fixed_assets", lambda s, f: s / f),
}


def indicators(amounts):
    values = {
        k: Decimal(v) for k, v in amounts.items() if k in FIELDS and v is not None
    }
    with localcontext(prec=144):
        legacy = calculate_features(values)
        outputs = {}
        problems = {}
        for n in range(1, 65):
            key = f"X{n}"
            old = legacy.get(f"Attr{n}")
            if old:
                if old["value"] is None:
                    problems[key] = {
                        k: old[k] for k in ("missing_fields", "zero_denominator")
                    }
                else:
                    outputs[key] = old["value"]
                continue
            if n not in FORMULAS:
                problems[key] = {"reason": "requires_history_or_definition_review"}
                continue
            inputs, compute = FORMULAS[n]
            names = inputs.split()
            missing = [k for k in names if k not in values]
            if missing:
                problems[key] = {"missing_fields": missing}
            elif n == 29 and values["total_assets"] <= 0:
                problems[key] = {"reason": "nonpositive_assets"}
            else:
                try:
                    value = float(compute(*(values[k] for k in names)))
                    if not math.isfinite(value):
                        raise ArithmeticError
                    outputs[key] = value
                except ArithmeticError:
                    problems[key] = {"reason": "undefined_division_or_range"}
    return outputs, problems


def project(record):
    """Project one reviewed period only. All model outputs remain research inputs."""
    vals, why = indicators(record["amounts"])
    blockers = []
    start = record["period_start"]
    if record["basis"] != "actual":
        blockers.append("not_actual")
    if not start or (
        date.fromisoformat(record["period_end"]) - date.fromisoformat(start)
    ).days not in (364, 365):
        blockers.append("not_full_year")
    if record["missing_flow_start"]:
        blockers.append("missing_flow_start")
    if record["conflicts"]:
        blockers.append("conflicting_values")
    if record.get("alignment_conflict"):
        blockers.append("period_conflict")
        vals, why = {}, {f"X{n}": {"reason": "period_conflict"} for n in range(1, 65)}
    if record["accounting_errors"]:
        blockers.append("accounting_check_failed")
    if Decimal(record["amounts"].get("total_assets", "0")) <= 0:
        blockers.append("nonpositive_or_missing_assets")
    tiers = {}
    for tier, order in TIERS.items():
        missing = [x for x in order if x not in vals]
        tiers[tier] = {"unavailable": missing, "size": len(order)}
        if not blockers and not missing:
            tiers[tier]["columns"] = list(order.values())
            tiers[tier]["vector"] = [vals[x] for x in order]
    return {
        "mode": "research_only",
        "scoring_enabled": False,
        "source_commit": MANIFEST["source_commit"],
        "indicators": vals,
        "diagnostics": why,
        "blockers": blockers,
        "tiers": tiers,
    }
