"""Local-only FinChat context for a selected period. No web or generator requests."""

from __future__ import annotations
from decimal import Decimal, InvalidOperation
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .retrieval import HybridRetriever
from src.financial_import.statements import FIELDS


def _period(profile, period_end, currency, basis):
    """Select reviewed numeric fields explicitly. Never attach underlying papers or notes."""
    if profile.get("schema") != "finvision.company.v1" or profile.get("unit") != "base_currency_unit":
        raise ValueError("Unknown company schema.")
    rows = [
        r
        for r in profile["periods"]
        if (r["period_end"], r["currency"], r["basis"]) == (period_end, currency, basis)
    ]
    if len(rows) != 1:
        raise ValueError(
            "Choose exactly one company period, currency and reporting basis."
        )
    r = rows[0]
    if (
        r["missing_flow_start"]
        or r["accounting_errors"]
        or r["conflicts"]
        or r["alignment_conflict"]
    ):
        raise ValueError("Resolve conflicting company data before using it in FinChat.")
    if any(type(i) is not int or not 0 <= i < len(profile["facts"]) for i in r["fact_ids"]):
        raise ValueError("Invalid source index.")
    return r


def company_context(profile, *, period_end, currency, fields, basis="actual"):
    r = _period(profile, period_end, currency, basis)
    if isinstance(fields, str) or not fields or set(fields) - FIELDS.keys():
        raise ValueError("Choose recognized financial items.")
    items = []
    for key in dict.fromkeys(fields):
        if key not in r["amounts"]:
            raise ValueError(f"Missing reviewed amount for {key}.")
        try:
            amount = Decimal(r["amounts"][key])
        except InvalidOperation as error:
            raise ValueError("Invalid company value.") from error
        if not amount.is_finite():
            raise ValueError("Invalid company value.")
        source = r["derived"].get(key, key)
        ids = [
            i
            for i in r["fact_ids"]
            if profile["facts"][i]["field"] == source
            and profile["facts"][i]["amount"] is not None
        ]
        facts = [profile["facts"][i] for i in ids]
        if any(
            (f["period_end"], f["currency"], f["basis"])
            != (period_end, currency, basis)
            for f in facts
        ):
            raise ValueError("Unexpected reporting period.")
        if not any(Decimal(f["amount"]) == amount for f in facts):
            raise ValueError("Untraceable company item.")
        items.append(
            {
                "field": key,
                "amount": format(amount, "f"),
                "fact_ids": ids,
                "sources": [_source(f) for f in facts],
            }
        )
    return {
        "scope": "private_local",
        "period_end": period_end,
        "period_start": r["period_start"],
        "basis": basis,
        "currency": currency,
        "unit": profile["unit"],
        "items": items,
    }


def retrieve_with_company(
    library: HybridRetriever, profile, *, public_topic, **selection
):
    """Join two distinct evidence sources locally. Only the public topic enters retrieval."""
    private = company_context(profile, **selection)
    return {"company": private, "public": library.search(public_topic, "EGY")}


def _source(fact):
    return {k: fact[k] for k in ("file_id", "sheet", "cell", "status")}


def lookup_company(*, profile, question, period_end, currency, basis="actual"):
    """Retrieve line items by their longest matching bilingual name within one period."""
    from src.financial_import.mappings import normalize_label

    if not isinstance(question, str) or not 1 <= len(question) <= 900:
        raise ValueError("Provide a short question.")
    row = _period(profile, period_end, currency, basis)
    text = " " + normalize_label(question) + " "
    matches = []
    for key, spec in FIELDS.items():
        names = (key, spec.label, *spec.aliases)
        for name in names:
            alias = normalize_label(name)
            if f" {alias} " in text:
                matches.append((alias, key))
    # Do not answer "total sales" using "sales" if the requested total is missing.
    keys = sorted(
        {
            key
            for alias, key in matches
            if key in row["amounts"]
            and not any(
                f" {alias} " in f" {other} " and alias != other for other, _ in matches
            )
        }
    )
    if keys:
        result = company_context(
            profile, period_end=period_end, currency=currency, basis=basis, fields=keys
        )
    else:
        result = {
            "scope": "private_local",
            "period_end": period_end,
            "currency": currency,
            "basis": basis,
            "items": [],
        }
    result["unmapped"] = []
    for i in row["fact_ids"]:
        f = profile["facts"][i]
        if f["field"] or not f["label"] or f["amount"] is None:
            continue
        if (f["period_end"], f["currency"], f["basis"]) != (
            period_end,
            currency,
            basis,
        ):
            continue
        if (
            f" {normalize_label(f['label'])} " in text
            and Decimal(f["amount"]).is_finite()
        ):
            result["unmapped"].append(
                {
                    "label": f["label"],
                    "amount": f["amount"],
                    "fact_id": i,
                    "source": _source(f),
                    "status": "needs_mapping",
                }
            )
    result["status"] = (
        "found" if keys else ("needs_mapping" if result["unmapped"] else "no_match")
    )
    return result


def schedule_context(profile, *, table_index, row_index, field):
    """Local drill-down for one selected schedule value. No aggregation or FX inference."""
    if profile.get("schema") != "finvision.company.v1" or any(
        type(index) is not int or index < 0 for index in (table_index, row_index)
    ):
        raise ValueError("Choose a schedule and a row.")
    table = profile["schedules"][table_index]
    row = table["rows"][row_index]
    if (
        table["unit"] != "source_as_reported"
        or field.startswith("_")
        or field.endswith("_id")
        or field
        in {
            "rule",
            "counterparty",
            "direction",
            "category",
            "scenario_name",
            "basis",
            "currency",
            "month",
            "issue_date",
            "cash_date",
            "issue_month",
            "cash_month",
        }
    ):
        raise ValueError("Choose a numeric measure.")
    amount = row[field]
    if not isinstance(amount, str) or not Decimal(amount).is_finite():
        raise ValueError("Missing numeric value.")
    return {
        "scope": "private_local",
        "status": "source_only",
        "unit": table["unit"],
        "field": field,
        "value": amount,
        "kind": table["kind"],
        "file_id": table["file_id"],
        "sheet": table["sheet"],
        "row_index": row_index,
        "location": {
            k: row[k]
            for k in (
                "_row",
                "_column",
                "month",
                "basis",
                "currency",
                "issue_date",
                "cash_date",
            )
            if k in row
        },
    }
