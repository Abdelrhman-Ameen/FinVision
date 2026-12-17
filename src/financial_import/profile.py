"""Build one versioned company document. Keep source material out of model inputs."""

from decimal import Decimal, localcontext

from .mappings import normalize_label
from .preparation import (
    _validate_period_metadata,
    _column_letter,
    _text,
    _basis,
    _date_value,
)
from .projections import project
from .statements import FIELDS, parse_amount, accounting_warnings

SCHEDULES = {
    "monthly cash flow": "monthly_cash_flow",
    "operating schedule": "operations",
    "operations and debt": "operations",
    "ar and ap": "invoices",
    "invoices": "invoices",
    "scenarios and checks": "scenarios",
    "scenario tests": "scenarios",
}
ALIASES = {
    "period": "month",
    "الشهر": "month",
    "نوع الفترة": "basis",
    "رصيد اول الفترة": "opening_cash",
    "رصيد اخر الفترة": "closing_cash",
    "اجمالي المدفوعات": "total_outflows",
    "اجمالي التحصيل": "total_inflows",
    "side": "direction",
    "counterparty or batch": "counterparty",
    "amount in currency": "amount_original",
    "egp per currency unit": "fx_rate_egp",
    "amount in egp": "amount_egp",
    "usd receipts in egp": "usd_customer_receipts_egp",
    "usd supplier payments in egp": "usd_supplier_payments_egp",
    "capital expenditure": "capex",
    "fx rate": "egp_per_usd",
    "export sales": "export_sales_egp",
    "opening bank loan principal": "opening_debt",
    "closing bank loan principal": "closing_debt",
    "paid full time staff": "paid_headcount",
    "average monthly payroll per person": "monthly_payroll_per_person",
    "floating annual interest rate": "annual_interest_rate",
    "new loan proceeds": "loan_proceeds",
    "interest paid and expensed": "interest_paid",
    "capital contribution": "equity_injections",
    "income tax provision": "income_tax_expense",
    "usd supplier invoices in egp": "usd_supplier_invoices_egp",
    "case": "scenario_name",
    "what the case changes": "rule",
    "funding to protect floor": "expected_funding_gap",
}
for field, spec in FIELDS.items():
    for label in spec.aliases:
        ALIASES.setdefault(normalize_label(label), field)
ALIASES.update({"closing cash": "closing_cash", "cash balance": "closing_cash"})


def _key(label):
    name = normalize_label(_text(label))
    return ALIASES.get(name, name.replace(" ", "_"))


def _value(key, cell):
    raw = _text(cell)
    if key == "basis":
        return _basis(raw) or raw
    if key in ("month", "issue_date", "cash_date", "issue_month", "cash_month"):
        return _date_value(raw, end_of_year=False) or raw
    if key.endswith("_id") or key in (
        "counterparty",
        "direction",
        "category",
        "currency",
        "rule",
    ):
        return raw
    try:
        return format(parse_amount(raw), "f")
    except ValueError:
        return raw or None


def schedules(sources):
    """Normalize schedule labels without mixing quantities, rates and monetary units."""
    for source in sources:
        for sheet in source["sheets"]:
            name = normalize_label(sheet["name"])
            if name not in SCHEDULES:
                continue
            kind = SCHEDULES[name]
            rows = sheet["rows"]
            if not rows:
                continue
            header = max(
                range(min(40, len(rows))),
                key=lambda i: sum(
                    isinstance(v, str) and bool(v.strip()) and not v[:1].isdigit()
                    for v in rows[i]
                ),
            )
            table = {
                "file_id": source["id"],
                "sheet": sheet["name"],
                "kind": kind,
                "unit": "source_as_reported",
                "rows": [],
            }
            if name == "operations and debt":
                index = next(
                    (
                        i
                        for i, r in enumerate(rows)
                        if r and _key(r[0]) == "monthly_operating_and_debt_inputs"
                    ),
                    None,
                )
                if index is None:
                    continue
                for j, cell in enumerate(rows[index]):
                    if j < 2 or not _date_value(_text(cell)):
                        continue
                    entry = {
                        "month": _value("month", cell),
                        "_column": _column_letter(j),
                    }
                    for r in rows[index + 1 :]:
                        if r and _text(r[0]) and len(r) > j:
                            key = _key(r[0])
                            entry[key] = _value(key, r[j])
                    table["rows"].append(entry)
            else:
                keys = [_key(k) for k in rows[header]]
                for i, row in enumerate(rows[header + 1 :], header + 2):
                    if (
                        kind == "scenarios"
                        and table["rows"]
                        and not any(_text(cell) for cell in row)
                    ):
                        break
                    entry = {"_row": i}
                    for key, v in zip(keys, row):
                        if not key or not _text(v):
                            continue
                        if key in entry:
                            key = f"{key}_duplicate_{len(entry)}"
                        entry[key] = _value(key, v)
                    if len(entry) > 1:
                        table["rows"].append(entry)
            yield table


def _locations(payload):
    analysis = payload["analysis"]
    for statement in analysis["statements"]:
        periods = {
            p["id"]: _validate_period_metadata(
                p, payload.get("periods", {}).get(p["id"], {})
            )
            for p in statement["periods"]
        }
        for item in statement["items"]:
            field = payload.get("mappings", {}).get(item["id"]) or None
            for v in item["values"]:
                meta = periods[v["period_id"]]
                value = v.get("amount")
                try:
                    with localcontext(prec=144):
                        scaled = format(parse_amount(str(value)) * meta["scale"], "f")
                except ValueError:
                    scaled = None
                yield {
                    "file_id": statement["id"].split(":")[0],
                    "sheet": statement["sheet"],
                    "statement": statement["statement_type"],
                    "cell": v["source_cell"],
                    "label": item["label"],
                    "field": field,
                    "raw": value,
                    "amount": scaled,
                    "status": v.get("status", "provided"),
                    **meta,
                }


def _checks(amounts):
    vals = {k: Decimal(v) for k, v in amounts.items()}
    checks = accounting_warnings(vals)
    for total, parts in (
        ("cash_balance", ["opening_cash", "net_change_in_cash"]),
        (
            "net_change_in_cash",
            ["operating_cash_flow", "investing_cash_flow", "financing_cash_flow"],
        ),
    ):
        if total in vals and all(k in vals for k in parts):
            if abs(vals[total] - sum(vals[k] for k in parts)) > Decimal("0.01"):
                checks.append(f"Reconcile {total} against {' + '.join(parts)}.")
    return checks


def build_profile(payload, rows):
    analysis = payload["analysis"]
    sources = analysis.get("sources", [])
    facts = list(_locations(payload))
    periods = []
    for row in rows:
        meta = {k: row[k] for k in ("period_start", "period_end", "basis", "currency")}
        ids = [
            i
            for i, f in enumerate(facts)
            if all(f[k] == meta[k] for k in ("period_end", "basis", "currency"))
        ]
        amounts = {k: row[k] for k in FIELDS if row[k] is not None}
        conflicts = sorted(
            {
                facts[i]["field"]
                for i in ids
                if facts[i]["field"]
                and facts[i]["amount"] is not None
                and facts[i]["field"] not in amounts
            }
        )
        derived = {}
        if (
            payload.get("ppe_is_all_fixed_assets") is True
            and "property_and_equipment_net" in amounts
            and ("fixed_assets" not in amounts and "fixed_assets" not in conflicts)
        ):
            amounts["fixed_assets"] = amounts["property_and_equipment_net"]
            derived["fixed_assets"] = "property_and_equipment_net"
        record = {
            **meta,
            "amounts": amounts,
            "derived": derived,
            "fact_ids": ids,
            "conflicts": conflicts,
            "alignment_conflict": any(
                "period_alignment" in v for v in row["missing_inputs"].values()
            ),
            "accounting_errors": _checks(amounts),
            "warnings": row["warnings"],
        }
        record["missing_flow_start"] = any(
            facts[i]["statement"] in ("income_statement", "cash_flow_statement")
            and facts[i]["field"]
            and facts[i]["amount"] is not None
            and not facts[i]["period_start"]
            for i in ids
        )
        record["research"] = project(record)
        periods.append(record)
    return {
        "schema": "finvision.company.v1",
        "company": analysis["company"].strip(),
        "unit": "base_currency_unit",
        "sources": sources,
        "facts": facts,
        "periods": periods,
        "schedules": list(schedules(sources)),
        "source_scope": "Visible non-empty sheets. Formula results use workbook caches.",
        "unmapped_fact_ids": [i for i, f in enumerate(facts) if not f["field"]],
    }
