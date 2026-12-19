"""Compile reviewed PDF grids into addressable facts. Keep all raw cells, including missing ones."""

from dataclasses import dataclass
from decimal import Decimal
import re

from .data_tools.public_tables import Grid

# Terminology for search, never evidence for a number.
TERMS = {
    "Number of schools": "عدد المدارس",
    "Student enrolment": "عدد الطلاب المقيدين",
    "Student capacity": "الطاقة الاستيعابية للطلاب",
    "Implied utilisation (%)": "نسبة الإشغال",
    "Available seats": "المقاعد المتاحة",
    "Student-Teacher Ratio": "نسبة الطلاب للمعلمين",
    "Av. Gross Tuition Fees (AED)": "متوسط الرسوم الدراسية",
    "Operating revenue": "الإيرادات التشغيلية",
    "Premium schools": "المدارس المميزة",
    "Government partnerships": "الشراكات الحكومية",
    "% of Operating Revenues": "نسبة من الإيرادات التشغيلية",
    "Non-operating revenue": "الإيرادات غير التشغيلية",
    "Total revenues": "إجمالي الإيرادات",
    "Number of Teachers": "عدد المعلمين",
    "Admin Staff Size": "عدد الإداريين",
    "Capacity (No. Students)": "الطاقة الاستيعابية للطلاب",
    "Number of Students": "عدد الطلاب",
    "Pupil Teacher Ratio (PTR)": "نسبة الطلاب للمعلمين",
    "Pupil Admin Ratio (PAR)": "نسبة الطلاب للإداريين",
    "Utilization": "نسبة الإشغال",
    "Tuition Revenue": "إيرادات المصروفات الدراسية",
    "% of Revenue": "نسبة من الإيرادات",
    "Other Revenue": "إيرادات أخرى",
    "Total Revenue": "إجمالي الإيرادات",
    "Normalized EBITDA": "الربح المعدل قبل الفوائد والضرائب والإهلاك والاستهلاك",
    "Normalized EBITDA Mgn.": "هامش الربح المعدل قبل الفوائد والضرائب والإهلاك والاستهلاك",
    "Normalized Net Profit": "صافي الربح المعدل",
    "Normalized NPM": "هامش صافي الربح المعدل",
    "Higher Education": "التعليم العالي",
    "K-12 Education": "التعليم المدرسي",
    "Total": "الإجمالي",
    "Agriculture Forestry Fishing": "الزراعة والغابات وصيد الأسماك",
    "Agriculture, Forestry and Fishing": "الزراعة والغابات وصيد الأسماك",
    "Extractive Industries": "الصناعات الاستخراجية",
    "Mining Quarrying": "التعدين والمحاجر",
    "Petroleum": "البترول",
    "Gas": "الغاز",
    "Natural Gas": "الغاز الطبيعي",
    "Other Extraction": "استخراجات أخرى",
    "Other Extractive Industries": "صناعات استخراجية أخرى",
    "Manufacturing Industries": "الصناعات التحويلية",
    "Petroleum Refining": "تكرير البترول",
    "Other Manufacturing": "صناعات تحويلية أخرى",
    "Electricity": "الكهرباء",
    "Water Sewerage": "المياه والصرف الصحي",
    "Construction": "التشييد والبناء",
    "Transportation and Storage": "النقل والتخزين",
    "Communication": "الاتصالات",
    "Information": "المعلومات",
    "Suez Canal": "قناة السويس",
    "Wholesale and Retail Trade": "تجارة الجملة والتجزئة",
    "Financial Intermediaries Auxiliary Services": "الوساطة المالية والخدمات المساعدة",
    "Social Security and Insurance": "الضمان الاجتماعي والتأمين",
    "Accommodation and Food Service Activities": "الإقامة وخدمات الطعام الفنادق والمطاعم",
    "Real Estate Activities": "الأنشطة العقارية",
    "Real Estate Ownership": "الملكية العقارية",
    "Business Services": "خدمات الأعمال",
    "General Government": "الحكومة العامة",
    "Social Services": "الخدمات الاجتماعية",
    "Education": "التعليم",
    "Health": "الصحة",
    "Other Services": "خدمات أخرى",
    "Total GDP (Total Gross Value Added)": "إجمالي القيمة المضافة",
    "Total (at Factor Cost)": "الإجمالي بتكلفة عوامل الإنتاج",
}
AR = {k.casefold(): v for k, v in TERMS.items()}


def number(raw):
    text = raw.strip().replace("−", "-").translate(str.maketrans("٠١٢٣٤٥٦٧٨٩٫٬", "0123456789.,"))
    if text.casefold() in ("", "-", "—", "–", "n/a"):
        return None
    match = re.fullmatch(r"(\()?([+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)(\))?(%|x| pps)?", text)
    if not match or bool(match[1]) != bool(match[3]) or (match[1] and match[2][0] in "+-"):
        raise ValueError("Invalid numeric cell")
    return Decimal(match[2].replace(",", "")) * (-1 if match[1] else 1)


def clean(text):
    return re.sub(r"^[a-zA-Z][.)]\s+|\s+\d+(?:/\d+)+$|\*$", "", text).strip()


@dataclass(frozen=True)
class Cell:
    table: str
    row: int
    column: int
    metric: str
    segment: str
    period: str
    unit: str
    raw: str

    @property
    def key(self):
        return f"{self.table}:r{self.row + 1}:c{self.column + 1}"

    @property
    def value(self):
        return number(self.raw)

    @property
    def label(self):
        return " · ".join(filter(None, (self.metric, self.segment, self.period, self.unit)))


def cells(grid: Grid):
    """Only period-level amounts. Publisher change columns are preserved in Grid, never mixed with levels."""
    rows = grid.rows
    for j in range(1, len(rows[0])):
        heading = rows[grid.headers - 1][j]
        date = re.fullmatch(r"(Q4 )?(?:FY )?(\d{2}|\d{4})/(\d{2}|\d{4})(?: \(EGP million\))?", heading)
        if not date:
            if re.match(r"Chg\.|Difference|YoY|% change", heading):
                continue
            raise ValueError("Unrecognized period heading")
        a, b = [2000 + int(x) if len(x) == 2 else int(x) for x in date.groups()[1:]]
        if b != a + 1:
            raise ValueError("Non-consecutive fiscal period")
        period = f"{date[1] or ''}FY {a}/{b}"
        segment = rows[0][j] if grid.headers > 1 else ""
        for i in range(grid.headers, len(rows)):
            row = rows[i]
            metric = clean(row[0])
            raw = row[j]
            if number(raw) is None:
                continue
            if metric.startswith("%"):
                metric = clean(rows[i - 1][0]) + " " + metric
            if raw.endswith("%"):
                unit = "%"
            elif "ratio" in metric.lower():
                unit = "x"
            elif "(AED)" in metric:
                unit = "AED"
            elif grid.heading == "Revenues" and "enrolment" not in metric:
                unit = "AED million"
            elif rows[0][0] == "(EGP million)" or grid.heading.startswith("GDP at factor cost"):
                unit = "EGP million"
            elif metric.casefold() in {
                "student enrolment",
                "number of schools",
                "student capacity",
                "available seats",
                "number of teachers",
                "admin staff size",
                "capacity (no. students)",
                "number of students",
            }:
                unit = "count"
            else:
                raise ValueError(f"Unreviewed unit for {metric}")
            yield Cell(grid.key, i, j, metric, segment, period, unit, raw)
