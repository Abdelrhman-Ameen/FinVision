"""Grounded calendar dimensions for equal allocations. No invented time constants."""

from dataclasses import dataclass, replace
from decimal import Decimal, localcontext
import re

from .facts import Fact, canonical, extract_facts
from .cash_plan import fmt
from .programs import require

# Only exact calendar conversions. A year has no fixed number of days or ISO weeks.
PARTS = {("year", "month"): 12, ("year", "quarter"): 4, ("quarter", "month"): 3, ("week", "day"): 7}
PATTERNS = {
    "year": r"سنو|السنه|عام كامل|\byear|\bannual",
    "quarter": r"ربع سنوي|ربع السنه|الربع|ربع العام|\bquarter",
    "month": r"شهر|\bmonth",
    "week": r"اسبوع|\bweek",
    "day": r"يوم|\bday|\bdaily",
}
LABELS = {"month": "شهر", "quarter": "ربع", "day": "يوم", "week": "أسبوع", "year": "سنة"}
SPLIT = re.compile(
    r"باقي|متبقي|مقسم|موزع|بالتساوي|متساوي|اقساط|remainder|remaining|rest\b|spread|equal|instal+ments?"
)
FIRST = re.compile(r"(?:اول (?:شهر|يوم|ربع)|(?:الشهر|اليوم|الربع) الاول|first (?:month|day|quarter))")
UPFRONT = re.compile(r"مقدم|مقدما|upfront|down payment|deposit")
EXTRA = re.compile(r"اضاف[هي] (?:الي|علي)|فوق|in addition|on top|plus (?:the )?first")


@dataclass(frozen=True)
class Allocation:
    total: Fact
    advances: tuple[Fact, ...]
    period: str
    size: int
    count: int
    index: int
    denominator: Fact
    selectors: tuple[Fact, ...]
    ambiguous: bool
    bounds: tuple[Fact, ...] = ()

    @property
    def operands(self):
        return (self.total, *self.advances, self.denominator)

    @property
    def roles(self):
        return {
            self.total.span_id: "total",
            **{f.span_id: "deposit" for f in self.advances},
            self.denominator.span_id: "duration",
        }

    @property
    def upfront(self):
        return sum(f.value for f in self.advances)

    def validate(self, spec):
        # Aliases and presentation cannot move an installment into the numerator.
        last = spec.steps[-1]
        require(last.op in {"allocate", "div"} and last.right == self.denominator.span_id, "period")
        spec.steps[-1] = last.model_copy(update={"op": "allocate"})
        require(all(s.op in {"add", "sub"} for s in spec.steps[:-1]), "period")
        signs = {last.left: 1}
        for i, step in reversed(list(enumerate(spec.steps[:-1], 1))):
            sign = signs.get(f"t{i}", 0)
            signs[step.left] = sign
            signs[step.right] = sign if step.op == "add" else -sign
        require(
            signs.get(self.total.span_id) == 1 and all(signs.get(f.span_id) == -1 for f in self.advances),
            "direction",
        )

    def describe(self, report, ar):
        report["coverage"].update({f.span_id: "period_index" for f in self.selectors})
        report["coverage"].update({f.span_id: "calendar_bound" for f in self.bounds})
        report["calendar"] = {
            "unit": self.period,
            "size": self.size,
            "count": self.count,
            "index": self.index,
            "total": str(self.total.value),
            "advance": str(self.upfront),
            "ambiguous": self.ambiguous,
        }
        return render(report, self.index, ar)


def explicit_range(facts):
    """Resolve a whole duration and a paid prefix of the same unit, in either order."""
    spans = [f for f in facts if f.role == "duration"]
    prefix = [f for f in spans if re.search(r"(?:اول|first|initial)\s*$", f.left)]
    if len(spans) != 2 or len(prefix) != 1:
        return None
    start = prefix[0]
    end = next(f for f in spans if f != start)
    require(start.unit_basis == end.unit_basis and end.unit_basis in LABELS, "period")
    require(
        all(not f.currency and not f.value % 1 for f in spans) and 0 < start.value < end.value <= 1200,
        "period",
    )
    return end, start


def calendar(question, facts):
    text = canonical(question)
    if not SPLIT.search(text) or not re.search(
        r"شهري|يوميا|اسبوعي|ربع سنوي|متساوي|بالتساوي|equal|spread|monthly|daily|quarterly|instal+ment", text
    ):
        return None
    match = [
        (a, b, n)
        for (a, b), n in PARTS.items()
        if re.search(PATTERNS[a], text) and re.search(PATTERNS[b], text)
    ]
    bounds = explicit_range(facts)
    if not match and not bounds:
        return None
    money = [f for f in facts if f.role == "money"]
    if not money or not re.search(
        r"قسط|دفع|مدفوع|مصروف|صرف|ميزاني|دفعات|قسم|وزع|متساوي|paid|pay|equal|spread|instal+ment", text
    ):
        return None
    if bounds:
        require(not match and not EXTRA.search(text), "period")
        whole, unit, size = "range", bounds[0].unit_basis, int(bounds[0].value)
    else:
        require(len(match) == 1, "period")
        whole, unit, size = match[0]
    selectors = tuple(f for f in facts if f.role == "index")
    durations = [f for f in facts if f.role == "duration"]
    require(
        len(selectors) <= 1
        and (bounds or len(durations) <= 1)
        and len(facts) == len(money) + len(selectors) + len(durations),
        "period",
    )
    require(all(f.unit_basis == unit and 1 <= f.value <= size for f in selectors), "period_index")
    require(len({f.currency for f in money if f.currency}) <= 1, "currency")
    require(
        not any(
            f.fact_status == "superseded" or f.period_type not in {whole, unit, "one_time", "unknown"}
            for f in money
        ),
        "period",
    )
    first = FIRST.search(text)
    require(len(money) == 1 or first or bounds or UPFRONT.search(text), "period")
    require(len(money) <= 2, "period")
    require(not re.search(r"فائده|بتزيد|بزياده|غير متساوي|interest|unequal|increasing", text), "period")
    if bounds:
        require(
            len(money) == 2
            and not re.search(
                r"(?:ل?كل) (?:شهر|اسبوع|يوم|سنه)|(?:per|each|every) (?:month|week|day|year)", text
            ),
            "period",
        )
        # Do not infer direction by magnitude. Look for an explicit total.
        totals = [
            m
            for m in money
            if re.search(r"\b(?:total|budget|اجمالي|ميزانيه)\b", re.split("[.,،;]", m.left)[-1])
        ]
        if len(totals) == 1 and totals[0] == money[1]:
            money.reverse()
        require(len(totals) <= 1, "period")
        require(money[0].value > money[1].value and not any(f.period_type == unit for f in money), "period")
    total, *advances = money
    require(
        total.value > 0 and total.period_type != unit and sum(f.value for f in advances) <= total.value,
        "period",
    )
    require(
        not advances
        or re.search(r"باقي|متبقي|منهم|منها|شامل|remaining|rest\b|remainder|including|balance", text),
        "period",
    )
    require(not advances or not (first and first.start() < total.start), "period")
    require(
        not advances
        or not re.search(
            r"كل شهر|شهريا|per month|every month", advances[0].right.split("،")[0].split("والباقي")[0]
        ),
        "period",
    )
    # A one-off payment inside the period has no recurring cadence.
    require(all(f.value >= 0 and f.period_type != whole for f in advances), "period")
    advances = [replace(f, period_type="one_time") for f in advances]
    count = size - int(bool(first and advances and not EXTRA.search(text)))
    if bounds:
        count = size - int(bounds[1].value)
        require(not selectors or selectors[0].value > size - count, "period_index")
        d = Fact(
            "n", 0, 0, Decimal(count), str(count), "duration", "", unit, "unknown", "", "derived", "", ""
        )
    elif durations:
        d = durations[0]
        require(
            d.unit_basis in {unit, "installments"}
            and d.value in {size, size - 1}
            and (advances or d.value == size),
            "period",
        )
        count = int(d.value)

    else:
        d = Fact(
            "n", 0, 0, Decimal(count), str(count), "duration", "", unit, "unknown", "", "derived", "", ""
        )
    index = int(selectors[0].value) if selectors else 0
    return Allocation(
        total,
        tuple(advances),
        unit,
        size,
        count,
        index,
        d,
        selectors,
        bool(advances and not durations and not EXTRA.search(text)),
        bounds or (),
    )


def render(report, index, ar):
    info = report["calendar"]
    count, size = info["count"], info["size"]
    unit = info["unit"]
    name = LABELS[unit] if ar else unit
    amount = Decimal(info["advance"])
    total = Decimal(info["total"])
    with localcontext() as ctx:
        ctx.prec = 38
        part = (total - amount) / count
        first = amount + (part if count == size else 0)
        value = first if index == 1 else part
        alternate = size if count < size else size - 1
        other = (total - amount) / alternate
        if index == 1:
            other = amount + (other if alternate == size else 0)
    report["calendar"]["index"] = index
    currency = report["currency"]
    label = f"{name} {index}" if index else ("القسط" if ar else "Installment")
    report["text"] = (
        f"{label} ≈ {fmt(value)} {currency}. ({fmt(total)} − {fmt(amount)}) ÷ {count} ≈ {fmt(part)} {currency}."
    )
    note = (
        f"عدد الأقساط المتساوية {count}. إجمالي أول {name} {fmt(first)} {currency}."
        if ar
        else f"Spread across {count} equal periods. First {name} total {fmt(first)} {currency}."
    )
    if size - count > 1:
        note = (
            f"إجمالي المدفوع عن أول {size - count} فترات {fmt(amount)} {currency}. الباقي موزع على {count} فترات."
            if ar
            else f"The first {size - count} periods account for {fmt(amount)} {currency} in total. The balance covers {count} periods."
        )
    if info["ambiguous"]:
        note += (
            f" لو عدد الأقساط {alternate}، {label} ≈ {fmt(other)} {currency}."
            if ar
            else f" With {alternate} installments instead, {label} ≈ {fmt(other)} {currency}."
        )
    report["assumption"] = note
    output = report["outputs"]["result"]
    if index == 1 and amount:
        output.update(value=fmt(value).replace(",", ""), ref="first_period")
        report["steps"].append(
            dict(
                op="first_period",
                id="first_period",
                args=[k for k, b in report["inputs"].items() if b["role"] == "deposit"]
                + ([report["steps"][-1]["id"]] if count == size else []),
                value=str(value),
                unit="cash",
                currency=currency,
            )
        )
    return report


def lookup(report, question):
    text = canonical(question)
    facts = extract_facts(question)
    if (
        len(facts) != 1
        or facts[0].role != "index"
        or re.search(
            r"بدل|تصحيح|تعديل|مشروع|شرك|سعر|زود|اخصم|بحث|تضخم|فايده|دولار|ربح|مبيعات|instead|change|project|business|add|subtract|search|inflation|rate|revenue|profit",
            text,
        )
    ):
        return None
    if len(text.split()) > 5 and not re.search(r"مصروف|مدفوع|هدفع|القسط|pay|instal+ment|expense", text):
        return None
    info = report["calendar"]
    f = facts[0]
    if (
        f.unit_basis != info["unit"]
        or not 1 <= f.value <= info["size"]
        or (info["size"] - info["count"] > 1 and f.value <= info["size"] - info["count"])
    ):
        return None
    if report["steps"][-1]["op"] == "first_period":
        report["steps"].pop()
    last = report["steps"][-1]
    report["outputs"]["result"].update(value=fmt(Decimal(last["value"])).replace(",", ""), ref=last["id"])
    return render(report, int(f.value), bool(re.search("[ء-ي]", text)))
