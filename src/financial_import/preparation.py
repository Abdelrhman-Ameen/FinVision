"""Detect statement layouts and create a reviewable, normalized workbook payload."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation, localcontext
import re
from uuid import uuid4

from .mappings import MODEL_ID, normalize_label, suggest_mappings
from .statements import FIELDS, RATIOS, accounting_warnings, calculate_features, parse_amount


SCALE_OPTIONS = {1, 1000, 1000000}
_BASIS_NAMES = {
    "actual": "actual", "actuals": "actual", "reported": "actual", "realized": "actual",
    "forecast": "forecast", "projected": "forecast", "projection": "forecast", "budget": "forecast",
    "opening": "opening", "opening balance": "opening", "beginning": "opening",
    "closing": "closing", "historical": "historical",
}
_CURRENCIES = {
    "EGP": ("egp", "egyptian pound", "egyptian pounds", "جنيه مصري", "جنيه مصرى"),
    "USD": ("usd", "us dollar", "us dollars", "دولار أمريكي", "دولار امريكي"),
    "EUR": ("eur", "euro", "euros", "يورو"),
    "GBP": ("gbp", "pound sterling", "british pound", "جنيه إسترليني"),
    "SAR": ("sar", "saudi riyal", "ريال سعودي"),
    "AED": ("aed", "uae dirham", "emirati dirham", "درهم إماراتي"),
}
_ALIASES = {}
for _field, _spec in FIELDS.items():
    for _alias in (_field, _spec.label, *_spec.aliases):
        _ALIASES.setdefault(normalize_label(_alias), _field)


def _text(value: object) -> str:
    if isinstance(value, dict):
        value = value.get("value")
    if value is None:
        return ""
    return str(value).strip()


def _cell(row: list, column: int):
    return row[column] if column < len(row) else None


def _is_empty(value: object) -> bool:
    if isinstance(value, dict):
        return value.get("value") is None and value.get("status") != "formula_missing"
    return value is None or (isinstance(value, str) and not value.strip())


def _amount_text(value: object) -> str | None:
    if isinstance(value, dict):
        if value.get("status") in {"error", "formula_missing"}:
            return None
        value = value.get("value")
    if value is None or isinstance(value, bool):
        return None
    text = str(value).strip()
    if not text or text in {"—", "–", "-"}:
        return None
    try:
        parse_amount(text)
    except (ValueError, InvalidOperation):
        return None
    return text


def _has_amount_or_formula(value: object) -> bool:
    return _amount_text(value) is not None or (
        isinstance(value, dict) and value.get("status") in {"error", "formula_missing"}
    )


def _header_kind(value: object) -> str | None:
    label = normalize_label(value)
    if label in {"item", "line item", "account", "financial item", "item name", "description", "البند", "اسم البند"}:
        return "label"
    if label in {"amount", "reported amount", "value", "amount egp", "المبلغ", "القيمة", "المبلغ المعلن"}:
        return "amount"
    if "reporting currency" in label or label in {"currency", "العملة", "عملة التقرير"}:
        return "currency"
    if "unit multiplier" in label or label in {"scale", "multiplier", "مضاعف الوحدة"}:
        return "scale"
    if label in {"basis", "period basis", "type", "نوع الفترة", "نوع البيان"}:
        return "basis"
    if "period start" in label or "start date" in label or label in {"beginning date", "بداية الفترة"}:
        return "start"
    if "period end" in label or "end date" in label or label in {"year end", "reporting date", "نهاية الفترة", "السنة المالية"}:
        return "end"
    if label in {"period", "year", "fiscal year", "financial year", "السنة", "السنة المالية"}:
        return "year"
    if label in {"company", "company name", "entity", "الشركة"}:
        return "company"
    if label in {"currency code", "currency iso", "كود العملة"}:
        return "currency"
    return None


def _date_value(value: object, *, end_of_year: bool = True) -> str | None:
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, (int, float, Decimal)) and not isinstance(value, bool):
        try:
            numeric = float(value)
        except (TypeError, ValueError):
            return None
        if numeric.is_integer() and 1900 <= numeric <= 2100:
            return date(int(numeric), 12, 31).isoformat() if end_of_year else date(int(numeric), 1, 1).isoformat()
        if 20000 <= numeric <= 80000:
            return (date(1899, 12, 30) + timedelta(days=int(numeric))).isoformat()
        return None
    text = _text(value)
    if not text:
        return None
    if re.fullmatch(r"\d{5}(?:\.0+)?", text):
        try:
            serial = int(float(text))
            if 20000 <= serial <= 80000:
                return (date(1899, 12, 30) + timedelta(days=serial)).isoformat()
        except (ValueError, OverflowError):
            pass
    quarter = re.search(r"\bq([1-4])\s*[-/]?\s*(19\d{2}|20\d{2})\b", text, flags=re.I)
    if quarter is None:
        quarter = re.search(r"\b(19\d{2}|20\d{2})\s*[-/]?\s*q([1-4])\b", text, flags=re.I)
        if quarter:
            year, quarter_number = int(quarter.group(1)), int(quarter.group(2))
        else:
            year = quarter_number = None
    else:
        quarter_number, year = int(quarter.group(1)), int(quarter.group(2))
    if year and quarter_number:
        first_month = (quarter_number - 1) * 3 + 1
        quarter_start = date(year, first_month, 1)
        next_quarter = date(year + 1, 1, 1) if quarter_number == 4 else date(year, first_month + 3, 1)
        return (next_quarter - timedelta(days=1) if end_of_year else quarter_start).isoformat()
    month_value = None
    for fmt in ("%b %Y", "%B %Y", "%Y %b", "%Y %B", "%b-%Y", "%B-%Y", "%Y-%b", "%Y-%B"):
        try:
            month_value = datetime.strptime(text, fmt).date().replace(day=1)
            break
        except ValueError:
            continue
    if month_value:
        if not end_of_year:
            return month_value.isoformat()
        next_month = (month_value.replace(day=28) + timedelta(days=4)).replace(day=1)
        return (next_month - timedelta(days=1)).isoformat()
    match = re.search(r"(?:fy|fiscal year|year)?\s*(19\d{2}|20\d{2})\s*", text, flags=re.I)
    if match and len(re.sub(r"\D", "", text)) == 4 and not re.search(r"[/.-]",text):
        year = int(match.group(1))
        return date(year, 12, 31).isoformat() if end_of_year else date(year, 1, 1).isoformat()
    try:
        return date.fromisoformat(text).isoformat()
    except ValueError:
        pass
    possible = set()
    for fmt in ("%d/%m/%Y", "%m/%d/%Y", "%d-%m-%Y", "%m-%d-%Y"):
        try:
            possible.add(datetime.strptime(text, fmt).date().isoformat())
        except ValueError:
            continue
    return possible.pop() if len(possible) == 1 else None


def _basis(value: object, fallback: object = None) -> str | None:
    text = _text(value or fallback)
    if not text:
        return None
    key = normalize_label(text)
    if key in {"فعلي", "فعلى", "محـقق", "sample actual"}:
        return "actual"
    if key in {"توقعات", "متوقع", "base plan", "plan"}:
        return "forecast"
    return _BASIS_NAMES.get(key)


def _currency(value: object) -> str | None:
    text = normalize_label(value)
    if not text:
        return None
    for code, aliases in _CURRENCIES.items():
        if any(normalize_label(alias) == text for alias in aliases):
            return code
    compact = re.sub(r"[^a-z]", "", text).upper()
    if compact in _CURRENCIES:
        return compact
    return None


def _scale(value: object) -> int | None:
    if value is None or _text(value) == "":
        return None
    try:
        number = parse_amount(_text(value))
    except ValueError:
        number = None
    if number is not None and _text(value) != "000":
        return int(number) if number in SCALE_OPTIONS else None
    text = normalize_label(value)
    if text in {"unit", "units", "ones", "جنيه", "بالوحدة"} or "بالوحدة" in text:
        return 1
    if text in {"thousand", "thousands", "000", "egp 000", "بالالف", "بالالاف", "ألف", "الف", "الاف"} or re.search(r"\b(thousands?|000s?)\b", text):
        return 1000
    if text in {"million", "millions", "mn", "بال مليون", "بالمليون", "بالملايين", "مليون"} or re.search(r"\b(millions?|mn)\b", text):
        return 1000000
    try:
        parsed = parse_amount(_text(value))
        if parsed in SCALE_OPTIONS:
            return int(parsed)
    except (ValueError, InvalidOperation):
        return None
    return None


def _title_metadata(rows: list[list], header_index: int) -> dict:
    text = " ".join(_text(value) for row in rows[:header_index] for value in row if _text(value))
    detected = {code for code, aliases in _CURRENCIES.items()
                if any(f" {normalize_label(alias)} " in f" {normalize_label(text)} " for alias in aliases)}
    currency = detected.pop() if len(detected) == 1 else None
    scale = None
    lowered = normalize_label(re.sub(r"\b1,000,000\b", " millions ", text))
    if re.search(r"\b(thousands?|000s?)\b", lowered) or "بالالف" in lowered or "بالالاف" in lowered:
        scale = 1000
    elif re.search(r"\b(millions?|mn)\b", lowered) or "بالمليون" in lowered or "بالملايين" in lowered:
        scale = 1000000
    elif "in units" in lowered or "بالوحدة" in lowered:
        scale = 1
    return {"currency": currency, "scale": scale}


def _statement_type(name: str, rows: list[list], header_index: int | None, filename: str = "") -> str | None:
    normalized = normalize_label(name)
    if any(word in normalized for word in ("overview", "monthly", "schedule", "invoice", "scenario", "operation", "explanation", "notes", "read me", "assumption", "metadata", "cover", "تشغيلي", "شهري", "ملاحظات", "شرح")):
        return None
    if any(word in normalized for word in ("balance", "position", "مركز مالي")):
        return "balance_sheet"
    if any(word in normalized for word in ("income", "profit", "loss", "دخل", "ارباح")):
        return "income_statement"
    if any(word in normalized for word in ("cash flow", "cashflow", "تدفقات نقدية")):
        return "cash_flow_statement"
    title = " ".join(_text(value) for row in rows[:max(1, header_index or 1)] for value in row)
    title = normalize_label(title)
    if "position" in title or "مركز مالي" in title:
        return "balance_sheet"
    if "profit and loss" in title or "income statement" in title or "قائمة الدخل" in title:
        return "income_statement"
    if "statement of cash flows" in title or "قائمة التدفقات" in title:
        return "cash_flow_statement"
    generic_sheet = normalized in {"csv", "sheet", "sheet1", "worksheet", "ورقة", "ورقة 1"}
    file_hint = normalize_label(filename)
    if generic_sheet:
        if any(word in file_hint for word in ("balance sheet", "balance", "position", "مركز مالي")):
            return "balance_sheet"
        if any(word in file_hint for word in ("income", "profit and loss", "دخل", "ارباح")):
            return "income_statement"
        if any(word in file_hint for word in ("cash flow", "cashflow", "تدفقات نقدية")):
            return "cash_flow_statement"
    content = normalize_label(" ".join(_text(value) for row in rows for value in row))
    marker_sets = {
        "balance_sheet": ("total assets", "assets in total", "total liabilities", "total obligations", "current assets", "equity", "حقوق الملكية", "مجموع أصول الشركة", "إجمالي الخصوم"),
        "income_statement": ("net profit", "net income", "earnings for the year", "profit before tax", "sales revenue", "aggregate turnover", "total sales", "sales", "ebit", "صافي الربح", "الأرباح النهائية بعد الضريبة", "المبيعات بالكامل", "صافي إيراد النشاط"),
        "cash_flow_statement": ("customer receipts", "supplier payments", "opening cash", "closing cash", "net change in cash", "operating cash flow", "financing cash flow", "تحصيل العملاء", "مدفوعات الموردين", "رصيد أول الفترة", "رصيد آخر الفترة"),
    }
    scores = {kind: sum(normalize_label(marker) in content for marker in markers) for kind, markers in marker_sets.items()}
    best_type = max(scores, key=scores.get)
    if scores[best_type] >= 2:
        return best_type
    return None


def _find_header(rows: list[list]) -> tuple[int | None, list[str], dict[str, int]]:
    best = (None, [], {}, -1)
    for index, row in enumerate(rows[:40]):
        labels = [_text(value) for value in row]
        kinds = {kind: col for col, label in enumerate(labels) if (kind := _header_kind(label))}
        field_count = sum(1 for label in labels if normalize_label(label) in _ALIASES)
        period_header_count = sum(1 for value in labels if _period_header(value))
        score = len(kinds) * 2 + min(field_count, 8) + min(period_header_count, 4)
        if "label" in kinds and ("amount" in kinds or period_header_count):
            score += 8
        if score > best[3]:
            best = (index, labels, kinds, score)
    if best[3] < 4:
        return None, [], {}
    return best[0], best[1], best[2]


def _column_letter(index: int) -> str:
    result = ""
    while index >= 0:
        index, remainder = divmod(index, 26)
        result = chr(65 + remainder) + result
        index -= 1
    return result


def _period_key(period: dict) -> tuple:
    return (period.get("period_start"), period.get("period_end"), period.get("basis"), period.get("currency"), period.get("scale"))


def _new_period(statement: dict, raw: dict, index: int) -> dict:
    period = {
        "id": f"{statement['id']}:period:{index}",
        "period_start": raw.get("period_start"),
        "period_end": raw.get("period_end"),
        "basis": raw.get("basis"),
        "currency": raw.get("currency"),
        "scale": raw.get("scale"),
        "metadata_source": raw.get("metadata_source", ""),
    }
    statement["periods"].append(period)
    return period


def _add_item(statement: dict, item_by_label: dict, label: str, period: dict, amount: object, address: str, status: str | None = None) -> None:
    clean_label = _text(label)
    if not clean_label:
        return
    key = normalize_label(clean_label)
    item = item_by_label.get(key)
    if item is None:
        item = {"id": f"{statement['id']}:item:{len(item_by_label)}", "label": clean_label, "suggestions": [], "values": []}
        item_by_label[key] = item
        statement["items"].append(item)
    value = _amount_text(amount)
    if value is not None:
        item["values"].append({"period_id": period["id"], "amount": value, "source_cell": address,
                               "status": amount.get("status") if isinstance(amount, dict) else "provided"})
    elif isinstance(amount, dict) and amount.get("status") in {"formula_missing", "error"}:
        item["values"].append({"period_id": period["id"], "amount": None, "source_cell": address, "status": amount["status"]})


def _row_metadata(row: list, kinds: dict[str, int], title: dict, fallback_basis: object = None) -> dict:
    start_raw = _cell(row, kinds.get("start", -1)) if "start" in kinds else None
    end_raw = _cell(row, kinds.get("end", -1)) if "end" in kinds else None
    if end_raw is None and "year" in kinds:
        end_raw = _cell(row, kinds["year"])
    currency_raw = _cell(row, kinds["currency"]) if "currency" in kinds else None
    scale_raw = _cell(row, kinds["scale"]) if "scale" in kinds else None
    basis_raw = _cell(row, kinds["basis"]) if "basis" in kinds else None
    return {
        "period_start": _date_value(start_raw, end_of_year=False),
        "period_end": _date_value(end_raw),
        "basis": _basis(basis_raw, fallback_basis),
        "currency": _currency(currency_raw) if _text(currency_raw) else title.get("currency"),
        "scale": _scale(scale_raw) if _text(scale_raw) else title.get("scale"),
        "metadata_source": "worksheet columns" if any(key in kinds for key in ("start", "end", "year", "basis", "currency", "scale")) else "workbook title or user confirmation",
    }


def _analyze_long(statement: dict, rows: list[list], header_index: int, header: list[str], kinds: dict, title: dict) -> None:
    label_col, amount_col = kinds["label"], kinds["amount"]
    item_by_label = {}
    period_by_key = {}
    for row_index in range(header_index + 1, len(rows)):
        row = rows[row_index]
        label = _text(_cell(row, label_col))
        if not label or normalize_label(label) in {"period end", "period start", "basis", "reporting currency", "unit multiplier"}:
            continue
        amount_cell = _cell(row, amount_col)
        if _amount_text(amount_cell) is None and not (isinstance(amount_cell, dict) and amount_cell.get("status") in {"error", "formula_missing"}):
            continue
        metadata = _row_metadata(row, kinds, title)
        key = _period_key(metadata)
        period = period_by_key.get(key)
        if period is None:
            period = _new_period(statement, metadata, len(period_by_key))
            period_by_key[key] = period
        _add_item(statement, item_by_label, label, period, amount_cell, f"{_column_letter(amount_col)}{row_index + 1}")


def _analyze_wide_rows(statement: dict, rows: list[list], header_index: int, header: list[str], kinds: dict, title: dict) -> None:
    meta_cols = set(kinds.values())
    item_cols = []
    for column, label in enumerate(header):
        if column in meta_cols or not label:
            continue
        if any(_has_amount_or_formula(_cell(row, column)) for row in rows[header_index + 1:]):
            item_cols.append(column)
    if not item_cols:
        return
    item_by_label = {}
    period_by_key = {}
    for row_index in range(header_index + 1, len(rows)):
        row = rows[row_index]
        metadata = _row_metadata(row, kinds, title)
        if metadata.get("period_end") is None:
            # A year value is sometimes stored under an otherwise named period column.
            for column, name in enumerate(header):
                kind = _header_kind(name)
                if kind == "year" or normalize_label(name) in {"period", "date", "year end"}:
                    metadata["period_end"] = _date_value(_cell(row, column))
                    if metadata["period_end"]:
                        break
        if not any(_has_amount_or_formula(_cell(row, column)) for column in item_cols):
            continue
        key = _period_key(metadata)
        period = period_by_key.get(key)
        if period is None:
            period = _new_period(statement, metadata, len(period_by_key))
            period_by_key[key] = period
        for column in item_cols:
            _add_item(statement, item_by_label, header[column], period, _cell(row, column), f"{_column_letter(column)}{row_index + 1}")


def _period_header(value: object) -> dict | None:
    basis = _basis(value)
    if basis in {"actual", "forecast", "opening", "closing", "historical"}:
        return {"basis": basis}
    end = _date_value(value)
    if not end:
        return None
    text = normalize_label(value)
    basis = "forecast" if re.search(r"\b(plan|forecast|budget)\b", text) else (
        "actual" if re.search(r"\bactuals?\b", text) else None)
    period = {"period_end": end, "basis": basis}
    if re.search(r"\b(fy|year)\b", text) or re.fullmatch(r"\d{4}", text) or re.search(r"\bq[1-4]\b", text):
        period["period_start"] = _date_value(value, end_of_year=False)
    return period


def _analyze_period_columns(statement: dict, rows: list[list], header_index: int, header: list[str], kinds: dict, title: dict) -> None:
    label_col = kinds["label"]
    period_cols = {}
    for column, value in enumerate(header):
        if column == label_col:
            continue
        period = _period_header(value)
        if period:
            period_cols[column] = period
    if not period_cols:
        _analyze_wide_rows(statement, rows, header_index, header, kinds, title)
        return

    metadata_rows = {}
    for row_index, row in enumerate(rows[header_index + 1:], start=header_index + 1):
        label = _text(_cell(row, label_col))
        kind = _header_kind(label)
        if kind in {"start", "end", "basis", "currency", "scale", "year"}:
            metadata_rows[kind] = row

    for column, header_period in period_cols.items():
        metadata = dict(header_period)
        if header_index + 1 < len(rows):
            subheader = rows[header_index + 1]
            if not _text(_cell(subheader, label_col)):
                date_below = _date_value(_cell(subheader, column))
                if date_below:
                    metadata["period_end"] = date_below
        for kind, row in metadata_rows.items():
            raw_value = _cell(row, column)
            if kind == "start":
                metadata["period_start"] = _date_value(raw_value, end_of_year=False)
            elif kind in {"end", "year"}:
                metadata["period_end"] = _date_value(raw_value)
            elif kind == "basis":
                metadata["basis"] = _basis(raw_value, metadata.get("basis"))
            elif kind == "currency":
                metadata["currency"] = _currency(raw_value) if _text(raw_value) else title.get("currency")
            elif kind == "scale":
                metadata["scale"] = _scale(raw_value) if _text(raw_value) else title.get("scale")
        metadata.setdefault("currency", title.get("currency"))
        metadata.setdefault("scale", title.get("scale"))
        metadata.setdefault("metadata_source", "worksheet metadata rows or user confirmation")
        period = _new_period(statement, metadata, len(statement["periods"]))
        period["metadata_source"] = metadata["metadata_source"]

    period_by_col = {column: period for column, period in zip(period_cols, statement["periods"])}
    item_by_label = {}
    for row_index in range(header_index + 1, len(rows)):
        row = rows[row_index]
        label = _text(_cell(row, label_col))
        if not label or _header_kind(label) in {"start", "end", "basis", "currency", "scale", "year"}:
            continue
        if not any(_has_amount_or_formula(_cell(row, column)) for column in period_cols):
            continue
        for column in period_cols:
            _add_item(statement, item_by_label, label, period_by_col[column], _cell(row, column), f"{_column_letter(column)}{row_index + 1}")


def analyze_workbook(sheets: list[dict], filename: str) -> dict:
    """Return candidate line items and metadata for explicit user review."""
    statements = []
    ignored = []
    warnings = []
    source_prefix = uuid4().hex
    entities = set()
    for sheet_index, sheet in enumerate(sheets):
        rows = sheet.get("rows", [])
        header_index, header, kinds = _find_header(rows)
        statement_type = _statement_type(sheet.get("name", ""), rows, header_index, filename)
        if statement_type is None or header_index is None:
            ignored.append(sheet.get("name", f"Sheet {sheet_index + 1}"))
            continue
        if "company" in kinds:
            entities.update(_text(_cell(row, kinds["company"])) for row in rows[header_index + 1:]
                            if _text(_cell(row, kinds["company"])))
            if len(entities) > 1:
                raise ValueError("Split different companies into separate imports.")
        title = _title_metadata(rows, header_index)
        statement = {
            "id": f"{source_prefix}:sheet-{sheet_index}",
            "source_filename": filename,
            "sheet": sheet.get("name", f"Sheet {sheet_index + 1}"),
            "statement_type": statement_type,
            "layout": "",
            "periods": [],
            "items": [],
        }
        if "label" in kinds and "amount" in kinds:
            statement["layout"] = "long"
            _analyze_long(statement, rows, header_index, header, kinds, title)
        elif "label" in kinds and any(_period_header(value) for value in header):
            statement["layout"] = "periods_as_columns"
            _analyze_period_columns(statement, rows, header_index, header, kinds, title)
        else:
            statement["layout"] = "periods_as_rows"
            _analyze_wide_rows(statement, rows, header_index, header, kinds, title)
        if not statement["items"] or not statement["periods"]:
            warnings.append(f"Sheet '{statement['sheet']}' was identified as a financial statement, but no readable amounts and periods were found.")
            continue
        statements.append(statement)

    stem = re.sub(r"\.[^.]+$", "", filename)
    stem = re.sub(r"[_ -]+0\d[_ -].*$", "", stem)
    stem = re.sub(r"[_ -](Financials|Python)$", "", stem, flags=re.I)
    if not entities and re.fullmatch(r"(?:Company|\u0634\u0631\u0643\u0629) [\w]+", re.sub(r"[_-]+"," ",stem), flags=re.I):
        entities.add(re.sub(r"[_-]+"," ",stem))
    company = next(iter(entities), re.sub(r"[_-]+", " ", stem).strip())
    for statement in statements:
        statement["entity"] = next(iter(entities), None)
    labels = [item["label"] for statement in statements for item in statement["items"]]
    if len(set(labels)) > 512:
        raise ValueError("Review at most 512 distinct financial labels in one workbook.")
    suggestions, model = suggest_mappings(labels)
    for statement in statements:
        for item in statement["items"]:
            item["suggestions"] = suggestions.get(item["label"], [])
    if not statements:
        raise ValueError("No clear income statement, balance sheet, or cash flow statement was found. Check the sheet names and header rows.")
    return {
        "filename": filename,
        "entity": next(iter(entities), None),
        "sources": [{"id": source_prefix, "filename": filename, "sheets": sheets}],
        "company": company,
        "model": model,
        "statements": statements,
        "ignored_sheets": ignored,
        "warnings": warnings,
        "ratio_columns": list(RATIOS),
        "financial_columns": list(FIELDS),
        "requires_user_confirmation": True,
    }


def _validate_period_metadata(period: dict, override: dict) -> dict:
    result = {key: period.get(key) for key in ("period_start", "period_end", "basis", "currency", "scale")}
    for key in result:
        if key in override:
            result[key] = override[key]
    result["period_end"] = _date_value(result.get("period_end"))
    start = result.get("period_start")
    result["period_start"] = _date_value(start, end_of_year=False)
    if start and not result["period_start"]:
        raise ValueError("Invalid or ambiguous period start. Use YYYY-MM-DD.")
    if result["period_start"] and result["period_end"] and result["period_start"] > result["period_end"]:
        raise ValueError("Period start cannot follow period end.")
    if not result["period_end"]:
        raise ValueError("Provide an end date for every period before standardizing the data.")
    currency = str(result.get("currency") or "").strip().upper()
    if currency not in _CURRENCIES:
        raise ValueError("Use EGP, USD, EUR, GBP, SAR or AED for each period.")
    result["currency"] = currency
    basis = str(result.get("basis") or "").strip().casefold()
    if not basis:
        raise ValueError("Provide a basis for every period, such as actual, forecast, or opening.")
    result["basis"] = _basis(basis)
    if not result["basis"]:
        raise ValueError("Select actual, forecast, opening, closing or historical.")
    scale = _scale(result.get("scale"))
    if scale not in SCALE_OPTIONS:
        raise ValueError("Provide an amount unit for every period: units, thousands, or millions.")
    result["scale"] = scale
    return result


def _json_safe(value):
    if value is None:
        return None
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, float):
        return value if value == value and abs(value) != float("inf") else None
    return value


def normalize_workbook_dataframe(payload: dict):
    """Apply reviewed choices and return the normalized pandas DataFrame."""
    import pandas as pd

    analysis = payload.get("analysis")
    mapping_choices = payload.get("mappings", {})
    period_choices = payload.get("periods", {})
    if not isinstance(analysis, dict) or not isinstance(mapping_choices, dict) or not isinstance(period_choices, dict):
        raise ValueError("Review data is missing. Upload and analyze the file again.")
    if payload.get("reviewed") is not True:
        raise ValueError("Confirm that you reviewed the items and periods before generating the standardized dataset.")
    company = str(analysis.get("company") or "").strip()
    if not company or len(company) > 120:
        raise ValueError("Provide one company name, up to 120 characters.")
    if not analysis.get("statements"):
        raise ValueError("No financial statements were provided.")
    identities = {normalize_label(s.get("entity")) for s in analysis["statements"] if s.get("entity")}
    if len(identities) > 1 or (identities and normalize_label(company) not in identities):
        raise ValueError("Company IDs do not match. Review each company separately.")
    ids = [obj["id"] for s in analysis["statements"] for obj in s["periods"] + s["items"]]
    if len(ids) != len(set(ids)):
        raise ValueError("Duplicate item or period ID. Analyze the originals again.")
    collected: dict[tuple, dict] = {}
    source_statements: dict[tuple, list[str]] = {}
    diagnostics: dict[tuple, list[str]] = {}
    for statement in analysis.get("statements", []):
        valid_periods = {}
        for period in statement.get("periods", []):
            override = period_choices.get(period.get("id"), {})
            if not isinstance(override, dict):
                raise ValueError("Check the period data and currency and unit selections.")
            meta = _validate_period_metadata(period, override)
            if statement["statement_type"] == "balance_sheet":
                meta["period_start"] = None
            key = (company, meta["period_end"], meta["basis"], meta["currency"])
            record = collected.setdefault(key, {"metadata": meta, "values": {}})
            record.setdefault("scales", set()).add(meta["scale"])
            record.setdefault("period_alignment_conflict", False)
            existing_start = record["metadata"].get("period_start")
            current_start = meta.get("period_start")
            if existing_start and current_start and existing_start != current_start:
                record["metadata"]["period_start"] = None
                record["period_alignment_conflict"] = True
                diagnostics.setdefault(key, []).append("The period start dates differ across statements. The start date was left blank for review.")
            elif not existing_start and current_start and not record["period_alignment_conflict"]:
                record["metadata"]["period_start"] = current_start
            source_statements.setdefault(key, [])
            source_statements[key].append(
                f"{statement.get('source_filename', '')} · {statement.get('statement_type')} · {statement.get('sheet')}".strip(" ·")
            )
            valid_periods[period["id"]] = (key, meta)

        for item in statement.get("items", []):
            field = mapping_choices.get(item.get("id"))
            if not field:
                continue
            if field not in FIELDS:
                raise ValueError("Unknown mapping choice. Refresh the analysis and review the line items again.")
            for source_value in item.get("values", []):
                valid = valid_periods.get(source_value.get("period_id"))
                if valid is None:
                    raise ValueError("An amount references an unknown reporting period.")
                if source_value.get("amount") is None:
                    continue
                key, meta = valid
                try:
                    with localcontext(prec=144):
                        amount = parse_amount(str(source_value["amount"])) * meta["scale"]
                except (ValueError, InvalidOperation):
                    diagnostics.setdefault(key, []).append(f"An invalid value in {item.get('label')} was skipped ({source_value.get('source_cell', '')}).")
                    continue
                record = collected[key]
                record["values"].setdefault(field, []).append((amount, item.get("label"), source_value.get("source_cell")))

    columns = ["company", "period_start", "period_end", "basis", "currency", "unit_scale", "source_scale_multipliers", "source_statements", *FIELDS, *RATIOS, "missing_inputs", "warnings"]
    rows = []
    with localcontext() as context:
        context.prec = 144
        for key, record in sorted(collected.items(), key=lambda pair: (pair[0][1], pair[0][2], pair[0][3])):
            metadata = record["metadata"]
            if len(record.get("scales", ())) > 1:
                diagnostics.setdefault(key, []).append("Unit multipliers differ across statements. Each value was converted to base currency units using its own multiplier.")
            if record.get("period_alignment_conflict"):
                diagnostics.setdefault(key, []).append("Ratios were not calculated because period start dates do not align across statements. Review the dates and confirm again.")
            normalized = {}
            conflicts = []
            for field, entries in record["values"].items():
                distinct = {amount for amount, _, _ in entries}
                if len(distinct) > 1:
                    amounts = list(distinct)
                    tolerance = max(Decimal("0.000001"), max(abs(amount) for amount in amounts) * Decimal("0.000000000001"))
                    if max(amounts) - min(amounts) <= tolerance:
                        normalized[field] = entries[0][0]
                        continue
                    conflicts.append(f"Conflicting values were mapped to {FIELDS[field].label}. Review the source statements before using this item.")
                    continue
                normalized[field] = next(iter(distinct))
            ratios = calculate_features(normalized)
            if record.get("period_alignment_conflict"):
                for ratio in ratios.values():
                    ratio["value"] = None
            warnings = list(dict.fromkeys([*diagnostics.get(key, []), *conflicts, *accounting_warnings(normalized)]))
            missing_inputs = {
                name: {
                    "fields": ratio["missing_fields"],
                    "zero_denominator": ratio["zero_denominator"],
                    **({"period_alignment": "conflict"} if record.get("period_alignment_conflict") else {}),
                }
                for name, ratio in ratios.items()
                if ratio["missing_fields"] or ratio["zero_denominator"] or record.get("period_alignment_conflict")
            }
            row = {
                "company": key[0],
                "period_start": metadata.get("period_start"),
                "period_end": metadata["period_end"],
                "basis": metadata["basis"],
                "currency": metadata["currency"],
                "unit_scale": "base currency unit",
                "source_scale_multipliers": sorted(record.get("scales", ())),
                "source_statements": "; ".join(dict.fromkeys(source_statements.get(key, []))),
            }
            row.update({field: normalized.get(field) for field in FIELDS})
            row.update({name: ratios[name]["value"] for name in RATIOS})
            row["missing_inputs"] = missing_inputs
            row["warnings"] = warnings
            rows.append(row)

    frame = pd.DataFrame(rows, columns=columns)
    return frame


def confirm_workbook(payload: dict) -> dict:
    """Serialize the normalized DataFrame for the local HTTP API."""
    from .profile import build_profile
    frame = normalize_workbook_dataframe(payload)
    analysis = payload["analysis"]
    columns = list(frame.columns)
    safe_rows = [{key: _json_safe(value) if key not in {"missing_inputs", "warnings"} else value for key, value in row.items()} for row in frame.to_dict(orient="records")]
    return {
        "dataframe": {"columns": columns, "data": safe_rows},
        "profile": build_profile(payload, safe_rows),
        "ratio_definitions": {name: RATIOS[name][0] for name in RATIOS},
        "model": analysis.get("model", {"id": MODEL_ID, "available": False}),
    }
