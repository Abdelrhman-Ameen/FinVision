"""Local dimensions and evidence from the user's spans, independent of LLM labels."""

from dataclasses import dataclass
import re
from .facts import canonical
from .planner import named_currencies, BREAK_EVEN_REQUEST
from .reasoning import Binding, IntentPlan, Request
from .financial_program import InvalidProgram

# Linguistic relations, not a catalog of products. Preserve each source occurrence.
PER = re.compile(r"\b(?:each|per|apiece|every|لكل|كل|الواحده?|للوحده)\b|^لل[ء-ي]+")
OUTPUT = re.compile(r"انتج|عملت|انتاج|صنعنا|produced|output|manufactured|made\b")
YIELD = re.compile(r"بيعمل|يطلع|بينتج|بيطلع|ينتج|yield|produces?\b|makes?\b|gives?|producing")
LOSS = re.compile(r"هالك|تلف|تالف|باظ|معيوب|اتحرق|waste|defect|spoilt|damaged|lost|discard")
SALE = re.compile(r"بعت|باع|بعنا|بيعت|ببيع|sold\b|sell\b")
FLOW = re.compile(
    r"مبيعات|ايراد|دخلت|قبضت|حصلت|بعتها|بعت|بيع|باع|revenue|sales|income|received|sold|selling|sell\b"
)
COST = re.compile(
    r"تكلف|بيكلف|مصاريف|مصروف|دفع(?:ت|نا)|[هبتن]صرف|جبت|اشتري|شرا|خامات|تغليف|شحن|صيانه|عماله|ايجار|اعلان|نقل|مرتبات|expense|cost|paid|overhead|shipping|freight|rent|spent|bought|purchase|fee\b"
)
CLAUSE = r"[.،,;؛؟?!\n]"
PAYBACK = re.compile(r"كام شهر|كم شهر|how many months|payback")
NET = re.compile(r"صافي|هيصف|ربح|مكسب|خسار|\b(?:net|profit|surplus|loss)\b")
UNIT_WORD = re.compile(r"^([ء-يa-z]+)\b")


def before(f):
    return re.split(CLAUSE, f.left)[-1].strip()


def after(f):
    return re.split(CLAUSE, f.right)[0].strip()


def local_operands(text, rate, facts):
    """Source references preceding a rate in its statement, in reading order."""
    boundary = r"(?<!\d)\.|\.(?!\d)|[؛;؟?!\n]"
    start = max((m.end() for m in re.finditer(boundary, text[: rate.start])), default=0)
    return [f for f in facts if start <= f.start < rate.start and f.role not in {"index", "alias"}]


def rate_groups(question, facts, symbolic):
    """Expose local scope without inferring the sign or deciding the requested operation."""
    from .expressions import rate_phrase

    groups = {}
    text = canonical(question)
    for f in facts:
        if f.role != "ratio" or not local_balance(rate_phrase(f)):
            continue
        local = local_operands(text, f, facts)
        if not any(a.currency for a in local):
            continue
        key = tuple(a.span_id if symbolic else a.literal for a in local if a.role != "ratio")
        groups[key] = [a.span_id if symbolic else a.literal for a in [*local, f] if a.role == "ratio"]
    return [dict(inputs=list(k), adjustments_in_order=v) for k, v in groups.items()]


def local_balance(phrase):
    return re.search(r"\b(?:remainder|remaining|proceeds)\b|متبقي|حصيله|باقي", phrase)


def direction(text):
    matches = [
        (m.start(), role)
        for pattern, role in [(FLOW, "income"), (COST, "expense")]
        for m in pattern.finditer(text)
    ]
    return max(matches)[1] if matches else ""


def exchange_source(f):
    prefix = re.split(r"\d", f.literal, 1)[0]
    currencies = named_currencies(before(f) + " " + prefix)
    if f.currency and len(currencies) == 1 and f.currency not in currencies:
        return next(iter(currencies))
    return ""


@dataclass(frozen=True)
class Evidence:
    bindings: tuple
    units: dict
    rates: dict
    pairs: dict
    identities: tuple


def evidence(facts):
    """Assign IDs to observed unit anchors. A yield links two distinct dimensions."""
    roles, units, rates, pairs, labels = {}, {}, {}, {}, {}

    def unit(label):
        return labels.setdefault(label, f"U{len(labels) + 1}")

    for i, f in enumerate(facts):
        k = f.span_id
        left, r = before(f), after(f)
        next_fact = facts[i + 1] if i + 1 < len(facts) else None
        if f.role in {"index", "alias"}:
            roles[k] = "context"
        elif f.role == "ratio":
            roles[k] = "rate"
        elif f.role == "duration":
            roles[k] = "duration"
        elif exchange_source(f):
            roles[k] = "exchange"
        elif f.currency:
            roles[k] = direction(left) or "total"
        else:
            noun = UNIT_WORD.match(r)
            explicit = bool(
                f.role in {"measure", "count"}
                or YIELD.search(left)
                or OUTPUT.search(left)
                or LOSS.search(left + " " + r)
                or SALE.search(left)
                or (
                    noun
                    and next_fact
                    and next_fact.currency
                    and (PER.search(r) or re.search(r"\b(?:at|بسعر|ب)$", r))
                )
            )
            if not explicit or (not noun and f.role not in {"count", "measure"} and not YIELD.search(left)):
                roles[k] = direction(left) or "total"
                continue
            role = "quantity"
            if YIELD.search(left):
                role = "yield"
            elif SALE.search(left):
                role = "sold"
            elif OUTPUT.search(left):
                role = "produced"
            elif LOSS.search(left + " " + r):
                role = "loss"
            roles[k] = role
            label = f.unit_basis if f.role == "measure" else noun[1] if noun else k
            units[k] = unit(label)
    # Only use conservation identities when the relation itself was stated.
    groups = {r: [f for f in facts if roles[f.span_id] == r] for r in set(roles.values())}

    def unique(r):
        items = groups.get(r, [])
        return items[0] if len(items) == 1 else None

    raw, rate, output, waste, sold = map(unique, ("quantity", "yield", "produced", "loss", "sold"))
    identities = []
    if raw and rate:
        rates[rate.span_id] = raw.span_id
        if output:
            if raw.value * rate.value != output.value:
                raise InvalidProgram("inventory_balance")
            units[rate.span_id] = units[output.span_id]
            identities.append((output.span_id, raw.span_id, "mul", rate.span_id))
    if output and sold and sold.value > output.value:
        raise InvalidProgram("inventory_balance")
    if output and waste and sold:
        if output.value - waste.value != sold.value:
            raise InvalidProgram("inventory_balance")
        for f in (waste, sold):
            units[f.span_id] = units[output.span_id]
        identities.append((sold.span_id, output.span_id, "sub", waste.span_id))
    for i, f in enumerate(facts):
        k = f.span_id
        if k in units or roles[k] not in {"income", "expense", "total"}:
            continue
        prev = facts[i - 1] if i else None
        left, r = before(f), after(f)
        if (
            prev
            and prev.span_id in units
            and roles[prev.span_id] != "yield"
            and left
            and (
                PER.search(left + " " + r)
                or re.search(r"\b(?:at|بسعر|ب)$", left)
                or (f.unit_basis not in {"item", "total"} and f.unit_basis == prev.unit_basis)
            )
        ):
            pairs[k] = prev.span_id
            flow = direction(left) or direction(before(prev))
            roles[k] = (
                "variable"
                if flow == "expense"
                else "price"
                if flow == "income" or roles[prev.span_id] == "sold"
                else "total"
            )
        elif output and (PER.search(left) or PER.search(r)) and roles[k] == "expense":
            roles[k] = "variable"
            pairs[k] = output.span_id
    return Evidence(
        tuple(Binding(ref=f.span_id, role=roles[f.span_id], base="") for f in facts),
        units,
        rates,
        pairs,
        tuple(identities),
    )


def request_kind(question):
    text = canonical(question)
    if BREAK_EVEN_REQUEST.search(text):
        return "break_even"
    if NET.search(text) and not PAYBACK.search(text):
        return "net"
    return "calculate"


def local_plan(question, facts):
    return IntentPlan(
        scope="current",
        project="",
        mode="hypothetical" if any(f.fact_status == "hypothetical" for f in facts) else "reported",
        goals=[Request(kind=request_kind(question), quote="")],
        bindings=list(evidence(facts).bindings),
    )
