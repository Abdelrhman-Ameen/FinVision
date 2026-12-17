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
    "book_equity": FinancialField("Book value of equity", ("equity book value", "القيمة الدفترية لحقوق الملكية")),
    "constant_capital": FinancialField("Constant capital", ("permanent capital", "رأس المال الدائم")),
    "profit_on_sales": FinancialField("Profit on sales", ("profit from sales",)),
    "ebitda": FinancialField("EBITDA", ("earnings before interest taxes depreciation and amortization",)),
    "net_profit": FinancialField("Net profit", ("net profit", "net income", "profit for the year", "net profit after tax", "earnings for the year", "صافي الربح", "صافي الربح بعد الضريبة", "الأرباح النهائية بعد الضريبة")),
    "sales": FinancialField("Sales", ("sales", "المبيعات", "sales revenue", "turnover from trading", "صافي إيراد النشاط", "إيرادات المبيعات")),
    "total_sales": FinancialField("Total sales", ("total sales", "aggregate turnover", "المبيعات بالكامل", "اجمالي المبيعات")),
    "total_assets": FinancialField("Total assets", ("total assets", "assets in total", "اجمالي الأصول", "مجموع أصول الشركة")),
    "total_liabilities": FinancialField("Total liabilities", ("إجمالي الالتزامات", "total liabilities", "total obligations", "إجمالي الخصوم", "اجمالي الخصوم")),
    "current_assets": FinancialField("Current assets", ("الأصول المتداولة", "current assets", "assets realizable within a year", "short term assets", "أصول قصيرة الأجل")),
    "short_term_liabilities": FinancialField("Current liabilities", ("short term liabilities", "current liabilities", "obligations due within 12 months", "الالتزامات المتداولة", "الخصوم المتداولة", "الديون والالتزامات المستحقة خلال سنة")),
    "ebit": FinancialField("EBIT", ("earnings before interest and taxes", "operating earnings excluding interest and tax", "operating profit before interest and tax", "ebit", "الربح قبل الفوائد والضرائب", "ربح التشغيل قبل الفائدة والضريبة")),
    "equity": FinancialField("Equity", ("حقوق الملكية", "equity", "total equity", "shareholders equity", "owners funds", "owners’ funds", "صافي حقوق الملكية", "إجمالي حقوق الملكية", "حقوق المساهمين")),
    "inventory": FinancialField("Inventory", ("المخزون", "inventory", "inventories", "stock on hand", "مخزون", "بضاعة آخر المدة")),
    "receivables": FinancialField("Receivables", ("receivables", "trade receivables", "accounts receivable", "amounts due from customers", "الذمم المدينة", "مستحقات على العملاء")),
    "total_costs": FinancialField("Total costs", ("total costs", "combined costs", "aggregate costs and expenses", "اجمالي التكاليف", "مجموع التكاليف والمصروفات")),
    "cost_of_products_sold": FinancialField("Cost of products sold", ("تكلفة المنتجات المباعة",)),
    "fixed_assets": FinancialField("Fixed assets", ("الأصول الثابتة", "net fixed assets")),
    "property_and_equipment_net": FinancialField("Property and equipment, net", ("صافي الممتلكات والمعدات",)),
    "property_and_equipment_gross": FinancialField("Property and equipment at cost", ("تكلفة الممتلكات والمعدات",)),
    "domestic_sales": FinancialField("Domestic sales", ("المبيعات المحلية",)),
    "export_sales": FinancialField("Export sales", ("مبيعات التصدير",)),
    "cost_of_sales": FinancialField("Cost of sales", ("تكلفة المبيعات",)),
    "gross_profit": FinancialField("Gross profit", ("مجمل الربح",)),
    "payroll": FinancialField("Payroll", ("الرواتب", "الأجور")),
    "rent_and_utilities": FinancialField("Rent and utilities", ("الإيجار والمرافق",)),
    "marketing": FinancialField("Marketing", ("التسويق",)),
    "other_operating_expenses": FinancialField("Other operating expenses", ("مصروفات تشغيل أخرى",)),
    "depreciation": FinancialField("Depreciation", ("الإهلاك",)),
    "total_operating_expenses": FinancialField("Total operating expenses", ("operating expenses","المصروفات التشغيلية")),
    "operating_profit": FinancialField("Operating profit", ("Operating profit before finance costs","ربح التشغيل")),
    "interest_expense": FinancialField("Interest expense", ("مصروف الفوائد",)),
    "financial_expenses": FinancialField("Financial expenses", ("تكاليف التمويل",)),
    "profit_before_tax": FinancialField("Profit before tax", ("الربح قبل الضريبة",)),
    "income_tax_expense": FinancialField("Income tax expense", ("مصروف ضريبة الدخل",)),
    "extraordinary_items": FinancialField("Extraordinary items", ("بنود استثنائية",)),
    "accumulated_depreciation": FinancialField("Accumulated depreciation", ("مجمع الإهلاك",)),
    "trade_payables": FinancialField("Trade payables", ("accounts payable","الدائنون")),
    "income_tax_payable": FinancialField("Income tax payable", ("ضريبة الدخل المستحقة",)),
    "current_portion_of_bank_debt": FinancialField("Current portion of bank debt", ("القسط الجاري للقروض البنكية",)),
    "long_term_bank_debt": FinancialField("Long-term bank debt", ("قروض بنكية طويلة الأجل",)),
    "long_term_liabilities": FinancialField("Long-term liabilities", ("الالتزامات غير المتداولة",)),
    "short_term_securities": FinancialField("Short-term securities", ("أوراق مالية قصيرة الأجل",)),
    "paid_in_capital": FinancialField("Paid-in capital", ("رأس المال المدفوع",)),
    "share_capital": FinancialField("Share capital", ("رأس مال الأسهم",)),
    "retained_earnings": FinancialField("Retained earnings", ("الأرباح المحتجزة","الأرباح المرحلة")),
    "total_liabilities_and_equity": FinancialField("Total liabilities and equity", ("إجمالي الالتزامات وحقوق الملكية",)),
    "total_bank_debt": FinancialField("Total bank debt", ("إجمالي القروض البنكية",)),
    "opening_cash": FinancialField("Opening cash", ("رصيد أول الفترة",)),
    "customer_receipts": FinancialField("Customer receipts", ("تحصيلات العملاء",)),
    "supplier_payments": FinancialField("Supplier payments", ("Cash paid to suppliers","مدفوعات الموردين")),
    "payroll_paid": FinancialField("Payroll paid", ("الأجور المدفوعة",)),
    "other_operating_payments": FinancialField("Other operating payments", ("مدفوعات تشغيلية أخرى",)),
    "interest_paid": FinancialField("Interest paid", ("فوائد مدفوعة",)),
    "income_tax_paid": FinancialField("Income tax paid", ("ضريبة الدخل المدفوعة",)),
    "operating_cash_flow": FinancialField("Operating cash flow", ("التدفقات النقدية التشغيلية",)),
    "capex": FinancialField("Capital expenditure", ("النفقات الرأسمالية",)),
    "investing_cash_flow": FinancialField("Investing cash flow", ("التدفقات النقدية الاستثمارية",)),
    "loan_proceeds": FinancialField("Loan proceeds", ("متحصلات القروض",)),
    "principal_repaid": FinancialField("Principal repaid", ("سداد أصل القرض",)),
    "equity_injections": FinancialField("Equity injections", ("زيادة رأس المال",)),
    "dividends_paid": FinancialField("Dividends paid", ("توزيعات الأرباح المدفوعة",)),
    "financing_cash_flow": FinancialField("Financing cash flow", ("التدفقات النقدية التمويلية",)),
    "net_change_in_cash": FinancialField("Net change in cash", ("صافي التغير في النقدية",)),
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
    if len(value) > 64 or not NUMBER.fullmatch(value):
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
        if abs(assets - (liabilities + equity)) > max(Decimal("0.01"), abs(assets) * Decimal("0.000000000001")):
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
    if abs(assets - (liabilities + equity)) > max(Decimal("0.01"), abs(assets) * Decimal("0.000000000001")):
        return ["Balance sheet check: total assets differ from total liabilities plus equity beyond the rounding tolerance."]
    return []
