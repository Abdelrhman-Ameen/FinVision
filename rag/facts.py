"""Version 2 financial facts. Offsets refer to the normalized user turn, never generated prose."""

from dataclasses import dataclass, replace
from decimal import Decimal
import re

from .planner import AMOUNTS, collect_amounts, normalize_amounts


CONDITIONAL = re.compile(
    r"\b(?:و?(?:لو|افترض|بافتراض|فرض|نفترض|تخيل|افتراضي|افتراضيا)|if|suppose|assume|imagine|hypothetical)\b",
    re.I,
)


def hypothetical(text):
    from .cash_plan import normalize

    return bool(CONDITIONAL.search(normalize(text)))


@dataclass(frozen=True)
class Fact:
    span_id: str
    start: int
    end: int
    value: Decimal
    literal: str
    role: str
    item_id: str
    unit_basis: str
    period_type: str
    currency: str
    fact_status: str
    left: str
    right: str


def canonical(q):
    text = normalize_amounts(q).lower()
    text = re.sub(r"(?<=[ء-ي])(?=\d)", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def dimension(amount, left, right):
    if amount.percent:
        return "ratio", "rate"
    if not amount.currency and re.match(r"(?:(?:equal|monthly|weekly|quarterly) )+instal+ments?\b", right):
        return "duration", "installments"
    if not amount.currency and amount.value == amount.value.to_integral_value() and not amount.time_unit:
        for unit, pattern in {
            "month": r"شهر|month",
            "quarter": r"ربع|quarter",
            "day": r"يوم|day",
            "week": r"اسبوع|week",
            "year": r"سنه|year",
        }.items():
            if unit == "year" and amount.value >= 1000:
                continue
            if re.search(rf"(?:^|\s)(?:ال)?(?:{pattern})(?: رقم| number| #)?$", left):
                return "index", unit
    if amount.time_unit or amount.installment_count:
        return "duration", amount.time_unit or "installments"
    measures = {
        "kg": r"kg|كيلو(?:جرام)?",
        "ton": r"طن|tonnes?|tons?",
        "hour": r"ساعه|ساعات|hours?",
        "liter": r"لتر|litres?|liters?",
        "meter": r"متر|meters?|metres?",
    }
    for unit, pattern in measures.items():
        if not amount.currency and re.match(rf"(?:{pattern})\b", right):
            return ("duration" if unit == "hour" else "measure"), unit
    if not amount.currency and (
        re.match(
            r"(?:طالب|طلاب|عميل|عملاء|عياد|تذاكر|تذكره|مشترك|متدرب|طلب|قطعه|وحده|متدربين|متدربا|"
            r"عملا|شخص|اشخاص|عامل|عمال|موظف|موظفين|حفل|فرح|جلسه|people|persons?|employees?|workers?|users?|students?|orders?|tickets?|customers?|subscriptions?|units?|items?|seats?)\b|عياده",
            right,
        )
        or re.search(r"عدد (?:العملاء|المشتركين|الطلبات)|\b(?:students|customers|tickets)[: ]*$", left)
    ):
        return "count", "item"
    for unit, pattern in (
        ("box", "علبه|box"),
        ("carton", "كرتونه|carton"),
        ("roll", "لفه|بكره|roll|reel"),
        ("kg", "كيلو|kg"),
        ("bag", "شيكاره|كيس|bag"),
        ("item", "قطعه|وحده|تذكره|order|unit|item"),
        *measures.items(),
    ):
        if (
            re.match(rf"(?:(?:ل|لل|ال|في ال)|per |/)(?:{pattern})\b", right)
            or re.search(rf"(?:^|\s)(?:ال)?(?:{pattern})\b[^.،,]{{0,24}}\sب$", left)
            or re.search(
                rf"(?:^|\s)(?:ال)?(?:{pattern})(?:\s+(?:الواحده|تكلفتها|بسعر|price|cost|is|ب)){{0,3}}$", left
            )
        ):
            return "money", unit
    return "money", "total"


def extract_facts(question):
    text = canonical(question)
    spans = list(AMOUNTS.finditer(text))
    amounts = collect_amounts(text, [])
    if len(spans) != len(amounts):
        return ()
    facts = []
    for i, (span, (_, amount)) in enumerate(zip(spans, amounts)):
        left = text[spans[i - 1].end() if i else 0 : span.start()].strip()[-65:]
        right = text[span.end() : spans[i + 1].start() if i + 1 < len(spans) else None].strip()[:55]
        role, basis = dimension(amount, left, right)
        cadence = amount.cadence or (
            "one_time"
            if re.search(r"شراء|اشتري|تطوير|دفعه واحده|upfront|purchase|buy", left + " " + right[:16])
            else "unknown"
        )
        item = re.search(r"(?:صنف|منتج|item|product)\s+(\w+)", left)
        status = "hypothetical" if CONDITIONAL.search(text[: span.start()]) else "reported"
        if re.search(r"(?:بدل|instead of)\s*$", left):
            status = "superseded"
        facts.append(
            Fact(
                f"s{i + 1}",
                span.start() + len(span[0]) - len(span[0].lstrip()),
                span.end(),
                amount.value,
                amount.literal,
                role,
                item[1] if item else "",
                basis,
                cadence,
                amount.currency,
                status,
                left,
                right,
            )
        )
    # Resolve subset references only with an explicit partitive and exactly
    # one previously established count. Equal monetary amounts are independent.
    for i in range(2, len(facts)):
        part, whole = facts[i - 1 : i + 1]
        if (
            whole.currency
            or part.currency
            or whole.role not in {"money", "count"}
            or part.role not in {"money", "count"}
            or part.value % 1
            or not re.fullmatch(r"(?:(?:[a-zء-ي]+ )?(?:من(?: ال)?|out of|of the))", whole.left)
        ):
            continue

        def noun(f):
            m = re.match(r"([ء-يa-z]+)\b", f.right)
            return m.group(1) if m else ""

        matches = [
            f
            for f in facts[: i - 1]
            if (
                f.role == "count"
                or (
                    f.role == "money"
                    and not f.currency
                    and noun(f)
                    and noun(f) == noun(whole)
                    and re.search(r"\b(?:each|every|per|كل|لكل)\b", f.right)
                )
            )
            and f.value == whole.value
            and not f.item_id
            and whole.fact_status == part.fact_status
            and f.fact_status in {"reported", part.fact_status}
        ]
        if whole.role == "count":
            matches = [
                f for f in matches if re.findall(r"\w+", f.right)[:1] == re.findall(r"\w+", whole.right)[:1]
            ]
        if part.role == "count" and noun(part):
            matches = [f for f in matches if noun(f) == noun(part)]
        if len(matches) == 1 and not part.item_id and not whole.item_id:
            original = matches[0]
            facts[facts.index(original)] = replace(original, role="count", unit_basis="item")
            facts[i - 1] = replace(
                part, role="count", unit_basis="item", item_id="subset:" + matches[0].span_id
            )
            facts[i] = replace(whole, role="alias", unit_basis="item", item_id=matches[0].span_id)
    # Keep the rational denominator exact until the program applies the fraction.
    for match in re.finditer(
        r"\bو?(تلت|ثلث|ربع|نصف|نص|one third|half|quarter)\s+(?=(?:من |of )?(?:ال)?(?:اوردر|طلب|شحن|مبيع|مرتجع|orders|sales))",
        text,
    ):
        token = match[1]
        divisor = 3 if token in {"تلت", "ثلث", "one third"} else 4 if token in {"ربع", "quarter"} else 2
        facts.append(
            Fact(
                f"s{len(facts) + 1}",
                match.start(1),
                match.end(1),
                Decimal(divisor),
                token,
                "ratio",
                "",
                "reciprocal",
                "unknown",
                "",
                "hypothetical" if CONDITIONAL.search(text[: match.start()]) else "reported",
                text[max(0, match.start() - 30) : match.start()],
                text[match.end() : match.end() + 50],
            )
        )
    return tuple(facts)


def incompatible(facts):
    active = [f for f in facts if f.fact_status != "superseded"]
    money = [f for f in active if f.role == "money"]
    if len({f.currency for f in money if f.currency}) > 1:
        return "currency"
    if len({f.unit_basis for f in money if f.unit_basis != "total"}) > 1:
        return "basis"
    if len({f.period_type for f in money if f.period_type != "unknown"}) > 1:
        return "period"
    return ""
