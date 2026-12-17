"""Input contract and UCI Poland ratio calculations for reviewed statements."""

import re
import unicodedata
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, DecimalException, localcontext
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


@dataclass(frozen=True)
class FinancialField:
    label: str
    aliases: tuple[str, ...]


FIELDS = {
    "net_profit": FinancialField("Net profit", ("net profit", "net income", "profit for the year", "net profit after tax", "earnings for the year", "صافي الخسارة", "صافي الربح بعد الضريبة", "الأرباح النهائية بعد الضريبة")),
    "sales": FinancialField("Sales", ("sales", "sales revenue", "turnover from trading", "صافي إيراد النشاط", "إيرادات المبيعات")),
    "total_sales": FinancialField("Total sales", ("total sales", "aggregate turnover", "المبيعات بالكامل", "اجمالي المبيعات")),
    "total_assets": FinancialField("Total assets", ("total assets", "assets in total", "اجمالي الأصول", "مجموع أصول الشركة")),
    "total_liabilities": FinancialField("Total liabilities", ("total liabilities", "total obligations", "إجمالي الخصوم", "اجمالي الخصوم")),
    "current_assets": FinancialField("Current assets", ("current assets", "assets realizable within a year", "short term assets", "أصول قصيرة الأجل")),
    "short_term_liabilities": FinancialField("Current liabilities", ("short term liabilities", "current liabilities", "obligations due within 12 months", "الالتزامات المتداولة", "الخصوم المتداولة", "الديون والالتزامات المستحقة خلال سنة")),
    "ebit": FinancialField("EBIT", ("earnings before interest and taxes", "operating earnings excluding interest and tax", "operating profit before interest and tax", "ebit", "الربح قبل الفوائد والضرائب", "ربح التشغيل قبل الفائدة والضريبة")),
    "equity": FinancialField("Equity", ("equity", "total equity", "shareholders equity", "owners funds", "owners’ funds", "صافي حقوق الملكية", "إجمالي حقوق الملكية", "حقوق المساهمين")),
    "inventory": FinancialField("Inventory", ("inventory", "inventories", "stock on hand", "مخزون", "بضاعة آخر المدة")),
    "receivables": FinancialField("Receivables", ("receivables", "trade receivables", "accounts receivable", "amounts due from customers", "الذمم المدينة", "مستحقات على العملاء")),
    "total_costs": FinancialField("Total costs", ("total costs", "combined costs", "aggregate costs and expenses", "اجمالي التكاليف", "مجموع التكاليف والمصروفات")),
    "cash_balance": FinancialField("Cash and cash equivalents", ("cash and cash equivalents", "cash balance", "cash and near-cash assets", "closing cash", "رصيد آخر الفترة", "النقدية وما في حكمها")),
}

# Keep source definitions explicit and keep any uncomputable ratio visible.
RATIOS = {
    "Attr1": ("Net profit / total assets", ("net_profit",), "total_assets"),
    "Attr2": ("Total liabilities / total assets", ("total_liabilities",), "total_assets"),
    "Attr3": ("Working capital / total assets", ("current_assets", "short_term_liabilities"), "total_assets"),
    "Attr4": ("Current assets / current liabilities", ("current_assets",), "short_term_liabilities"),
    "Attr7": ("EBIT / total assets", ("ebit",), "total_assets"),
    "Attr9": ("Sales / total assets", ("sales",), "total_assets"),
    "Attr10": ("Equity / total assets", ("equity",), "total_assets"),
    "Attr23": ("Net profit / sales", ("net_profit",), "sales"),
    "Attr40": ("(Current assets - inventory - receivables) / current liabilities", ("current_assets", "inventory", "receivables"), "short_term_liabilities"),
    "Attr46": ("(Current assets - inventory) / current liabilities", ("current_assets", "inventory"), "short_term_liabilities"),
    "Attr51": ("Current liabilities / total assets", ("short_term_liabilities",), "total_assets"),
    "Attr58": ("Total costs / total sales", ("total_costs",), "total_sales"),
    "Attr63": ("Sales / current liabilities", ("sales",), "short_term_liabilities"),
}
NUMBER = re.compile(r"^[+-]?(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:\.[0-9]+)?$")
DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹٫٬−", "01234567890123456789.,-")


def parse_amount(raw: str) -> Decimal:
    value = unicodedata.normalize("NFKC", raw).translate(DIGITS).strip()
    if value.startswith("(") and value.endswith(")"):
        inner = value[1:-1].strip()
        if inner.startswith(("+", "-")):
            raise ValueError("The negative sign is repeated. Check the amount.")
        value = "-" + inner
    if not NUMBER.fullmatch(value):
        raise ValueError("Enter an amount such as 1250.50. Values in parentheses are treated as negative.")
    return Decimal(value.replace(",", ""))


class ReviewedItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    field: str
    amount: Annotated[str, Field(min_length=1, max_length=64)]
    scale: Literal[1, 1000, 1000000]

    @model_validator(mode="after")
    def validate_amount_and_field(self):
        if self.field not in FIELDS:
            raise ValueError("The financial item is not in the supported item list.")
        try:
            parse_amount(self.amount)
        except DecimalException as exc:
            raise ValueError("Check the amount format.") from exc
        return self


class ReviewedStatement(BaseModel):
    model_config = ConfigDict(extra="forbid")

    currency: Annotated[str, Field(pattern=r"^[A-Z]{3}$")]
    period_start: date
    period_end: date
    items: Annotated[list[ReviewedItem], Field(min_length=1, max_length=len(FIELDS))]

    @model_validator(mode="after")
    def check_statement(self):
        if self.period_start > self.period_end:
            raise ValueError("The period start date must be on or before its end date.")
        if len({item.field for item in self.items}) != len(self.items):
            raise ValueError("Select only one value for each financial item and check for duplicates.")
        return self


def as_decimal_string(number: Decimal) -> str:
    return format(number, "f")


def prepare_statement(review: ReviewedStatement) -> dict:
    # Keep normalized amounts exact through unit conversion and subtraction.
    with localcontext(prec=144):
        return calculate_statement(review)


def calculate_statement(review: ReviewedStatement) -> dict:
    values = {item.field: parse_amount(item.amount) * item.scale for item in review.items}
    features = calculate_features(values)

    warnings = []
    if all(key in values for key in ("total_assets", "total_liabilities", "equity")):
        assets, liabilities, equity = (values[key] for key in ("total_assets", "total_liabilities", "equity"))
        if abs(assets - (liabilities + equity)) > max(Decimal("0.01"), abs(assets) * Decimal("0.02")):
            warnings.append("Balance sheet check: total assets differ from total liabilities plus equity beyond the rounding tolerance.")
    return {
        "currency": review.currency,
        "period_start": review.period_start.isoformat(),
        "period_end": review.period_end.isoformat(),
        "amounts": {item: as_decimal_string(amount) for item, amount in values.items()},
        "features": features,
        "warnings": warnings,
    }


def calculate_features(values: dict[str, Decimal]) -> dict:
    features = {}
    for feature, (label, numerators, denominator) in RATIOS.items():
        missing = list(dict.fromkeys(field for field in (*numerators, denominator) if field not in values))
        zero = denominator in values and values[denominator] == 0
        result = None
        if not missing and not zero:
            numerator = values[numerators[0]] - sum(values[field] for field in numerators[1:])
            result = float(numerator / values[denominator])
        features[feature] = {
            "label": label,
            "value": result,
            "missing_fields": missing,
            "zero_denominator": denominator if zero else None,
        }
    return features


def accounting_warnings(values: dict[str, Decimal]) -> list[str]:
    if not all(key in values for key in ("total_assets", "total_liabilities", "equity")):
        return []
    assets, liabilities, equity = (values[key] for key in ("total_assets", "total_liabilities", "equity"))
    if abs(assets - (liabilities + equity)) > max(Decimal("0.01"), abs(assets) * Decimal("0.02")):
        return ["Balance sheet check: total assets differ from total liabilities plus equity beyond the rounding tolerance."]
    return []
