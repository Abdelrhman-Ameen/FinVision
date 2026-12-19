"""Extract quoted scenario inputs, then calculate the results with Decimal."""
from dataclasses import dataclass
from decimal import Decimal, ROUND_CEILING
import json
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .cash_plan import fmt, normalize
from .generation import GenerationProblem
from .planner import COUNT_WORDS, collect_amounts


class ScenarioInputs(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Channels(ScenarioInputs):
    price: int
    variable_cost: int
    fixed_cost: int
    platform_commission: int
    direct_share: int
    platform_fee: int | None
    direct_fee: int | None


class ExchangeExposure(ScenarioInputs):
    local_income: int
    local_cost: int
    usd_income_low: int | None
    usd_income_high: int | None
    usd_cost_low: int | None
    usd_cost_high: int | None
    egp_per_usd: int
    threshold_basis: Literal["low_net_usd", "high_net_usd", "none"]


class InterestChange(ScenarioInputs):
    principal: int
    months: int
    percentage_point_changes: list[int] = Field(min_length=1, max_length=5)


class CashLeg(ScenarioInputs):
    new_month: int = Field(ge=1, le=12)
    replacement_amount: int


class CashEvent(ScenarioInputs):
    flow: Literal["receipt", "payment"]
    original_month: int = Field(ge=1, le=12)
    original_amount: int
    replacements: list[CashLeg] = Field(min_length=1, max_length=8)


class CashSelection(ScenarioInputs):
    scenarios: list[list[int]] = Field(min_length=1, max_length=4)


class CashTimeline(CashSelection):
    opening: int
    receipts_per_month: int
    payments_per_month: int
    minimum_balance: int
    start_month: int = Field(ge=1, le=12)
    end_month: int = Field(ge=1, le=12)
    events: list[CashEvent] = Field(min_length=1, max_length=6)


@dataclass(frozen=True)
class Quote:
    value: Decimal
    literal: str
    context: str
    unit: str


@dataclass(frozen=True)
class ScenarioResult:
    text: str
    operation: str
    followup: str = ""


class CashPlanClarification(ValueError):
    pass


MONTHS = ("يناير", "فبراير", "مارس", "ابريل", "مايو", "يونيو", "يوليو", "اغسطس", "سبتمبر", "اكتوبر", "نوفمبر", "ديسمبر")
MONTH_NAMES = ("يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو", "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر")
MONTH_WORD = "|".join(MONTHS)
MONTH_RANGE = re.compile(rf"\bمن\s+({MONTH_WORD})\s+(?:لحد\s+|الي\s+|حتي\s+|ل\s*)({MONTH_WORD})\b")
PAYMENT_LABEL = re.compile(r"مدفوعات|مصاريف|مصروفات|بدفع|دفعت|payment|expense", re.I)
RECEIPT_LABEL = re.compile(r"تحصيل|مقبوضات|ايرادات|بحصل|قبض|receipt|collection", re.I)
EXPECTED_OUTPUT = re.compile(
    r"(?m)^\s*(?:\*{0,2}|#{1,6}\s*)"
    r"(?:الناتج (?:الصح|الصحيح|المتوقع)(?: للمراجعه)?|الاجابه (?:الصحيحه|المتوقعه)|expected (?:output|results?|answer))"
    r"\s*[*:：]*\s*$", re.I,
)
SCHEDULED_ITEM = re.compile(
    rf"\b(?:ضمن|جوه|من|في)\s+(?P<ledger>التحصيل|تحصيل|المقبوضات|مقبوضات|المدفوعات|مدفوعات)\s+"
    rf"(?:شهر\s+)?(?P<month>{MONTH_WORD})\b"
)
SCHEDULED_MONTH = re.compile(rf"^\s*(?:كان(?:ت)?\s+)?(?:ضمن|جوه|من|في)\s+(?:شهر\s+)?(?P<month>{MONTH_WORD})\b")
LEG_MONTH = re.compile(rf"^\s*(?:(?:هيدفع|تدفع|تتحصل)\s+)?(?:في|خلال)\s+(?:شهر\s+)?({MONTH_WORD})\b")
DESTINATION_MONTH = re.compile(rf"^\s*(?:(?:ه[يت]ت?اجل|اتاجلت?)\s+)?(?:لحد\s+|الي\s+|ل\s*)({MONTH_WORD})\b")
REPLACEMENT_WORD = re.compile(r"\b(?:منها|منه|بدلها|بدله|علي دفعات|(?:هي|هت)تقسم\w*|و?ي?تبدل\w*)\b")
CONTINUED_LEG = re.compile(r"^\s*(?:[،,]\s*و?|و)\s*$")
DISCOUNT_LABEL = re.compile(r"(?:خصم|توفير|discount|savings)\s*$", re.I)
EXTRA = re.compile(
    rf"\b(?:(?:ال|ل)?(?P<count>{'|'.join(COUNT_WORDS)})\s+(?:شهور|اشهر|شهر)"
    r"|(?P<share>نص|نصف|ربع|تلت|ثلث)(?=\s+(?:المبيعات|الطلبات|البيع))"
    r"|(?P<point>نقطه مئويه واحده))\b"
)
PROFILES = (
    (CashTimeline, "Cash schedule. Each event removes ONE original scheduled receipt or payment. Put ALL replacement payments "
                   "or collections in its replacements list. A leg that stays in the original month must still be included. "
                   "A simple delay has one leg with the same quote ID as the original amount. If the user gives an explicit "
                   "replacement schedule, use every amount and date, even if the revised total differs from the old amount. "
                   "A quoted discount is not a payment. Use the opening balance, the regular monthly receipts and payments, "
                   "and the cash safety floor, never the scenario figures or expected outputs. Month fields are calendar month "
                   "numbers. Copy any text-confirmed events exactly. Events are listed in user order. "
                   "Each scenario is a list of 1-based event indexes. "
                   "For first event alone and both events together, use [[1], [1, 2]]."),
    (Channels, "Two sales channels. Use the fixed base cost for both channels. platform_commission is the percentage of the sale "
               "price. direct_share is the percentage of direct orders in the mixed scenario. Fees are additional per-unit "
               "costs on each channel. Set a channel fee to null only when no additional fee was specified."),
    (ExchangeExposure, "EGP and USD cash flow. Use each quoted USD endpoint. Put each explicitly separate foreign expense under "
                       "cost and each foreign receipt under income. Use the same quote for low and high for a fixed amount, "
                       "and null for both when that side has no USD. Identify the threshold basis requested. High USD cost "
                       "or low USD receipt means low_net_usd; low USD cost or high USD receipt means high_net_usd."),
    (InterestChange, "Interest scenarios. principal is the unchanged loan balance. months is the time charged after the "
                     "interest change. percentage_point_changes are the increases in the annual rate and must be separate "
                     "quoted amounts. Do not use the bank's actual policy rate, a repricing date, or a comparison figure."),
)


def scenario_kind(text):
    if ("رصيد" in text and "كل شهر" in text and "حد الامان" in text and len(set(re.findall(MONTH_WORD, text))) >= 2):
        return CashTimeline
    if ("عموله" in text and "مباشر" in text
            and re.search(r"تعادل|اغطي|(?:ابيع|مبيعات)\s+كام", text)):
        return Channels
    if ("دولار" in text and "صافي" in text and re.search(r"بين|تتراوح|من|لحد", text)
            and re.search(r"سعر|الدولار ب", text)):
        return ExchangeExposure
    if ("قرض" in text and re.search(r"فرق.{0,22}(?:الفايده|الفائده)|تكلفه.{0,12}(?:الفايده|الفائده)", text)
            and re.search(r"نقط(?:ه|تين| مئوي)", text)):
        return InterestChange
    return None


def source_quotes(question, text, *, right_context=26):
    quotes = []
    for _, amount in collect_amounts(question, [], right_context=right_context):
        after = amount.context.partition(amount.literal)[2]
        if re.match(r"\s*(?:نقطه مئويه|نقاط مئويه|percentage points?)", after, re.I):
            unit = "percentage points"
        else:
            unit = "%" if amount.percent else amount.currency or amount.time_unit
        quotes.append(Quote(amount.value, amount.literal, amount.context, unit))
    for match in EXTRA.finditer(text):
        if match["count"]:
            value, unit = Decimal(COUNT_WORDS[match["count"]]), "month"
        elif match["share"]:
            value = {"نص": Decimal(50), "نصف": Decimal(50), "ربع": Decimal(25),
                     "تلت": Decimal(100) / 3, "ثلث": Decimal(100) / 3}[match["share"]]
            unit = "%"
        else:
            value, unit = Decimal(1), "percentage points"
        quotes.append(Quote(value, match[0], text[max(0, match.start() - 40):match.end() + 40], unit))
    return quotes


def quoted_value(quotes, index, allowed):
    if index is None:
        return Decimal(0)
    if not 1 <= index <= len(quotes):
        raise ValueError("Unknown quote")
    quote = quotes[index - 1]
    if quote.unit not in allowed or quote.value < 0:
        raise ValueError("Invalid operand unit")
    return quote.value


def quote_parts(quote):
    before, _, after = quote.context.partition(quote.literal)
    return before, after


def declared_cash_events(quotes):
    """Collect explicitly dated replacements linked to a scheduled cash item."""
    events = {}
    for offset, original in enumerate(quotes):
        before, after = quote_parts(original)
        if original.unit not in {"", "EGP"}:
            continue
        if scheduled := SCHEDULED_ITEM.search(after):
            flow = "payment" if "مدفوعات" in scheduled["ledger"] else "receipt"
        elif (scheduled := SCHEDULED_MONTH.match(after)) and (label := re.search(
            r"(تحصيل|مقبوضات|مدفوعات|دفعه)\s*(?:ب)?\s*$", before
        )):
            flow = "receipt" if label[1] in {"تحصيل", "مقبوضات"} else "payment"
        else:
            continue
        legs = []
        if move := DESTINATION_MONTH.match(after[scheduled.end():]):
            legs.append(CashLeg(new_month=MONTHS.index(move[1]) + 1, replacement_amount=offset + 1))
        elif offset and (date := LEG_MONTH.match(before)) and re.match(r"\s+بدل\b", before[date.end():]):
            legs.append(CashLeg(new_month=MONTHS.index(date[1]) + 1, replacement_amount=offset))
        elif offset + 1 < len(quotes) and REPLACEMENT_WORD.search(quote_parts(quotes[offset + 1])[0]):
            for index in range(offset + 1, len(quotes)):
                quote = quotes[index]
                suffix = quote_parts(quote)[1]
                date = LEG_MONTH.match(suffix)
                if not date or quote.unit not in {"", "EGP"}:
                    break
                legs.append(CashLeg(new_month=MONTHS.index(date[1]) + 1, replacement_amount=index + 1))
                if not CONTINUED_LEG.fullmatch(suffix[date.end():]):
                    break
        if legs:
            events[offset + 1] = CashEvent(flow=flow, original_month=MONTHS.index(scheduled["month"]) + 1,
                                          original_amount=offset + 1, replacements=legs)
    return events


def cash_baseline_refs(quotes, first_event=None):
    patterns = {
        "opening": rf"(?:\b(?:بدات|بدا)\s+(?:(?:اول|بدايه)\s+)?(?:{MONTH_WORD})\b|\bرصيد\b[^.!؟?،,]{{0,25}}"
                   rf"\b(?:اول|بدايه)\s+(?:{MONTH_WORD})\b)[^.!؟?،,]{{0,8}}$",
        "receipts_per_month": r"(?:\b(?:اقبض|احصل|بحصل|تحصيل|مقبوضات))\s*(?:ب)?\s*$",
        "payments_per_month": r"(?:\bو?(?:ادفع|بدفع|مدفوعات))\s*(?:ب)?\s*$",
        "minimum_balance": r"\bحد الامان(?: عندي| المطلوب)?\s*[:=]?\s*$",
    }
    references = {}
    for role, pattern in patterns.items():
        hits = [index for index, quote in enumerate(quotes, 1)
                if quote.unit in {"", "EGP"} and re.search(pattern, quote_parts(quote)[0])
                and (first_event is None or role == "minimum_balance" or index < first_event)]
        if role == "opening" and not hits:
            hits = [index for index, quote in enumerate(quotes, 1) if quote.unit in {"", "EGP"}
                    and re.search(r"\bمعاي[اه]\s*$", quote_parts(quote)[0])
                    and re.match(rf"\s+في البنك اول ({MONTH_WORD})\b", quote_parts(quote)[1])]
        if len(hits) == 1:
            references[role] = hits[0]
    return references


def complete_cash_schedule(quotes, declared, baseline):
    if len(baseline) != 4 or not declared or len(declared) > 6:
        return False
    used = set(baseline.values()) | declared.keys()
    used.update(leg.replacement_amount for event in declared.values() for leg in event.replacements)
    return all(index in used or quote.unit not in {"", "EGP"} or DISCOUNT_LABEL.search(quote_parts(quote)[0])
               for index, quote in enumerate(quotes, 1))


def explicit_cash_selection(text, declared, quotes):
    if len(declared) == 1:
        return [[], [1]] if re.search(r"قبل وبعد|مقارنه بالخطه الاصليه", text) else [[1]]
    if len(declared) != 2:
        return None
    alone = re.search(r"(?:^|[،؟.!])([^،؟.!]{1,150})(?:لوحده|لوحدها|\bبس\b|فقط)", text)
    if not alone:
        return [[1, 2]] if re.search(r"(?:طبق|جرب|دلوقتي).{0,35}(?:الاتنين|التغييرين)", text) else None
    after = text[alone.end():]
    if not re.search(r"مع بعض|مع عرض|ومعاه|وقبلت|مع التغيير|والمدفوعات", after):
        return None
    subject = alone[1]
    if re.search(r"العميل|فاتوره العميل|تحصيل|قبض|اجلت الفاتوره", subject):
        candidates = [n for n, event in enumerate(declared.values(), 1) if event.flow == "receipt"]
    elif re.search(r"تاجيل", subject):
        candidates = [n for n, event in enumerate(declared.values(), 1) if len(event.replacements) == 1
                      and event.replacements[0].replacement_amount == event.original_amount
                      and event.replacements[0].new_month != event.original_month]
    else:
        candidates = []
    if len(candidates) == 1:
        return [[candidates[0]], [1, 2]]
    # The user refers to the first described action without naming a new target.
    if re.search(r"التاجيل بس|التغيير الاول|القرار الاول", subject + " بس"):
        return [[1], [1, 2]]
    return None


def validate_cash_plan(plan, quotes, declared_events, baseline):
    plan = plan.model_copy(update=baseline)
    events = []
    handled = set()
    baseline_ids = {plan.opening, plan.receipts_per_month, plan.payments_per_month, plan.minimum_balance}
    original_ids = {event.original_amount for event in plan.events}
    leg_ids = set()
    if len(baseline_ids) != 4:
        raise ValueError("Cash baseline roles overlap")
    for event in plan.events:
        if event.original_amount in handled or event.original_amount in baseline_ids:
            raise ValueError("Original payment or receipt is used more than once")
        handled.add(event.original_amount)
        if declared := declared_events.get(event.original_amount):
            event = declared
        for leg in event.replacements:
            if leg.replacement_amount in baseline_ids or leg.replacement_amount in leg_ids:
                raise ValueError("Installment figure is reused")
            if (leg.replacement_amount in original_ids
                    and not (leg.replacement_amount == event.original_amount and len(event.replacements) == 1)):
                raise ValueError("Original figure used as a split installment")
            leg_ids.add(leg.replacement_amount)
            quote = quotes[leg.replacement_amount - 1] if 1 <= leg.replacement_amount <= len(quotes) else None
            if quote is None:
                raise ValueError("Unknown installment")
            if leg.replacement_amount != event.original_amount and (date := LEG_MONTH.match(quote_parts(quote)[1])):
                if MONTHS[leg.new_month - 1] != date[1]:
                    raise ValueError("Installment date does not match the quoted amount")
        explicit_part = any(re.search(r"\b(?:منها|منه)\s*$", quote_parts(quotes[leg.replacement_amount - 1])[0])
                            for leg in event.replacements)
        if event.flow == "receipt" and (len(event.replacements) > 1 or explicit_part):
            scheduled_total = sum(quoted_value(quotes, leg.replacement_amount, {"", "EGP"}) for leg in event.replacements)
            original = quoted_value(quotes, event.original_amount, {"", "EGP"})
            if scheduled_total != original:
                raise CashPlanClarification(
                    f"أقساط التحصيل مجموعها {fmt(scheduled_total)} جنيه، والمبلغ الأصلي {fmt(original)} جنيه. "
                    "تقصد إن قيمة الفاتورة اتغيرت، ولا فيه قسط ناقص أو مبلغ محتاج يتعدّل؟"
                )
        events.append(event)
    if declared_events.keys() - handled:
        raise ValueError("A stated change is missing from the scenario")
    return plan.model_copy(update={"events": events})


def explicit_inputs(kind, quotes, text):
    indexed = list(enumerate(quotes, 1))

    def one(indices):
        unique = list(dict.fromkeys(indices))
        return unique[0] if len(unique) == 1 else None

    def before(pattern, *, units=("", "EGP"), exclude=()):
        return one(index for index, quote in indexed if quote.unit in units and index not in exclude
                   and re.search(pattern + r"[^.!؟?،,]{0,22}$", quote_parts(quote)[0], re.I))

    if kind is InterestChange:
        principal = before(r"رصيد|قرض|principal|balance")
        durations = [index for index, quote in indexed if quote.unit == "month"]
        changes = [index for index, quote in indexed if quote.unit == "percentage points"]
        if principal and len({quotes[index - 1].value for index in durations}) == 1 and changes:
            return InterestChange(principal=principal, months=durations[0], percentage_point_changes=changes)
    if kind is Channels:
        fixed = before(r"ثابت\w*|fixed costs")
        platform_fee = before(r"تغليف اضافي|عموله ثابته|platform fee")
        direct_fee = before(r"مباشر\s+عليه\s+تحصيل|رسوم\s+المباشر|direct fee")
        price = before(r"ببيع|سعر|selling price", exclude=(fixed, platform_fee, direct_fee))
        variable = before(r"تكلف\w*|يكلف\w*|manufacturing cost|variable cost", exclude=(fixed, platform_fee, direct_fee))
        commission = one(index for index, quote in indexed if quote.unit == "%" and re.search(
            r"من سعر البيع|of (?:the )?sale price", quote_parts(quote)[1], re.I
        ))
        share = one(index for index, quote in indexed if quote.unit == "%" and re.search(
            r"^(?:\s*من)?\s+(?:المبيعات|الطلبات|البيع)\s+مباشر", quote_parts(quote)[1], re.I
        ))
        if all((price, variable, fixed, commission, share)):
            return Channels(price=price, variable_cost=variable, fixed_cost=fixed, platform_commission=commission,
                            direct_share=share, platform_fee=platform_fee, direct_fee=direct_fee)
    if kind is ExchangeExposure:
        rate = one(index for index, quote in indexed if quote.unit in {"", "EGP"} and (
            re.search(r"(?:سعر الدولار|الدولار[^.!،؟?]{0,12}|(?:علي|ب)سعر)\s*$", quote_parts(quote)[0], re.I)
            or re.match(r"\s+(?:للدولار|مقابل الدولار|per (?:usd|dollar))", quote_parts(quote)[1], re.I)
        ))
        costs = r"قطع (?:غيار|الاستبدال)|تكلف\w*|[بها]ت?دفع|مدفوعات|اشتراك|parts|cost|expense|pay"
        receipts = r"دخل|[بها]ت?قبض|ايراد|تحصيل|ارباح|ربح|receipts|income|revenue"
        groups = {}
        foreign = set()
        for index, quote in indexed:
            if quote.unit != "USD":
                continue
            low = index
            if (index > 1 and quotes[index - 2].unit in {"", "USD"}
                    and re.fullmatch(r"\s*(?:و|ل|الي|لحد|to|[-–])\s*", quote_parts(quote)[0], re.I)):
                low = index - 1
            label = quote_parts(quotes[low - 1])[0]
            hits = [(match.end(), name) for name, pattern in (("income", receipts), ("cost", costs))
                    for match in re.finditer(pattern, label, re.I)]
            if hits:
                side = max(hits)[1]
                if side in groups:
                    if (low == index and quote.value in {quotes[item - 1].value for item in groups[side]}
                            and re.search(r"صفر|اخسر|تعادل|zero|break.even", text)):
                        foreign.add(index)
                        continue
                    return None
                groups[side] = (low, index)
                foreign.update((low, index))
        if any(quote.unit == "USD" and index not in foreign for index, quote in indexed):
            return None
        local_income = before(receipts, exclude=(*foreign, rate))
        local_cost = before(costs, exclude=(*foreign, rate))
        if all((local_income, local_cost, rate)) and groups:
            target = "none"
            clauses = re.split(r"[؟?]+|\.\s+", text.rstrip(" ؟?"))
            last = clauses[-1]
            if re.search(r"صفر|اخسر|تعادل|zero|break.even", last):
                if re.search(r"اقل|ادني|lowest", last):
                    target = "low_net_usd" if re.search(receipts, last, re.I) or "cost" not in groups else "high_net_usd"
                elif re.search(r"اعلي|اقصي|highest", last) or len(groups) == 1:
                    target = "high_net_usd" if re.search(receipts, last, re.I) or "cost" not in groups else "low_net_usd"
            income = groups.get("income", (None, None))
            cost = groups.get("cost", (None, None))
            return ExchangeExposure(local_income=local_income, local_cost=local_cost, usd_income_low=income[0],
                                    usd_income_high=income[1], usd_cost_low=cost[0], usd_cost_high=cost[1],
                                    egp_per_usd=rate, threshold_basis=target)
    return None


def extraction_schema(kind, quotes):
    schema = kind.model_json_schema()
    for node in (schema, *schema.get("$defs", {}).values()):
        for key, field in node.get("properties", {}).items():
            if key.endswith("_month") or key == "scenarios":
                continue
            if key in {"platform_commission", "direct_share"}:
                allowed = {"%"}
            elif key == "months":
                allowed = {"month", ""}
            elif key == "percentage_point_changes":
                allowed = {"percentage points", "%", ""}
            elif key.startswith("usd_"):
                allowed = {"USD", ""}
            else:
                allowed = {"EGP", ""}
            ids = [index for index, quote in enumerate(quotes, 1) if quote.unit in allowed and not (
                key in {"original_amount", "replacement_amount"}
                and DISCOUNT_LABEL.search(quote_parts(quote)[0])
            )]
            choices = field.get("anyOf", [field.get("items", field)])
            for choice in choices:
                if choice.get("type") == "integer" and ids:
                    choice["enum"] = ids
    return schema


def channel_result(plan, quotes):
    def money(reference):
        return quoted_value(quotes, reference, {"", "EGP"})

    price, cost, fixed = map(money, (plan.price, plan.variable_cost, plan.fixed_cost))
    commission = quoted_value(quotes, plan.platform_commission, {"%"}) / 100
    share = quoted_value(quotes, plan.direct_share, {"%"}) / 100
    if commission > 1 or share > 1:
        raise ValueError("Invalid percentage")
    all_platform = price - cost - price * commission - money(plan.platform_fee)
    direct = price - cost - money(plan.direct_fee)
    mixed = (1 - share) * all_platform + share * direct

    def result(label, contribution):
        if contribution <= 0:
            return f"{label} المساهمة للوحدة {fmt(contribution)} جنيه، فمفيش نقطة تعادل بالمزيج ده."
        units = (fixed / contribution).to_integral_value(rounding=ROUND_CEILING)
        return f"{label} نقطة التعادل {fmt(units)} وحدة، بمساهمة {fmt(contribution)} جنيه للوحدة."

    applied = f"عمولة المنصة {fmt(commission * 100)}٪ من سعر البيع، يعني {fmt(price * commission)} جنيه للوحدة."
    return "\n".join((applied, result("لو كله على المنصة،", all_platform),
                      result(f"لو {fmt(share * 100)}٪ مباشر والباقي على المنصة،", mixed)))


def exchange_result(plan, quotes):
    def money(reference):
        return quoted_value(quotes, reference, {"", "EGP"})

    def usd(reference):
        return quoted_value(quotes, reference, {"", "USD"})

    local = money(plan.local_income) - money(plan.local_cost)
    income = usd(plan.usd_income_low), usd(plan.usd_income_high)
    costs = usd(plan.usd_cost_low), usd(plan.usd_cost_high)
    rate = money(plan.egp_per_usd)
    if rate <= 0 or income[0] > income[1] or costs[0] > costs[1] or not (income[1] or costs[1]):
        raise ValueError("Invalid exchange scenario")
    lower, upper = income[0] - costs[1], income[1] - costs[0]
    result = (f"الصافي بالجنيه قبل أثر الدولار {fmt(local)}. صافي التدفقات بالدولار من {fmt(lower)} إلى {fmt(upper)}. "
              f"على سعر {fmt(rate)} جنيه للدولار، الصافي الكلي من {fmt(local + lower * rate)} إلى "
              f"{fmt(local + upper * rate)} جنيه للفترة المذكورة.")
    if plan.threshold_basis != "none":
        net_usd = lower if plan.threshold_basis == "low_net_usd" else upper
        if not net_usd or -local / net_usd <= 0:
            return result + " مفيش سعر صرف موجب يوصل الصافي لصفر في الحالة دي."
        threshold = -local / net_usd
        direction = "فوق" if net_usd < 0 else "تحت"
        result += (f" عند صافي دولاري {fmt(net_usd)} دولار، الصافي يوصل لصفر عند {fmt(threshold)} جنيه للدولار تقريبًا، "
                   f"وتبدأ الخسارة {direction} السعر ده.")
    return result


def interest_result(plan, quotes):
    principal = quoted_value(quotes, plan.principal, {"", "EGP"})
    months = quoted_value(quotes, plan.months, {"", "month"})
    if not principal or not 1 <= months <= 120 or months != int(months):
        raise ValueError("Invalid loan inputs")
    changes = [quoted_value(quotes, index, {"", "%", "percentage points"}) for index in plan.percentage_point_changes]
    if not all(0 < change <= 100 for change in changes):
        raise ValueError("Invalid rate changes")
    return "\n".join(
        f"لو فائدة البنك الممول زادت {fmt(change)} نقطة مئوية سنويًا والرصيد فضل {fmt(principal)} جنيه، "
        f"فرق الفايدة خلال {fmt(months)} شهور = {fmt(principal * change / 100 * months / 12)} جنيه."
        for change in changes
    )


def timeline_result(plan, quotes, text):
    def money(reference):
        return quoted_value(quotes, reference, {"", "EGP"})

    opening, receipts, payments, floor = map(money, (plan.opening, plan.receipts_per_month,
                                                    plan.payments_per_month, plan.minimum_balance))
    mentioned = {index for index, label in enumerate(MONTHS, 1) if label in text}
    start, end = plan.start_month, plan.end_month
    if period := MONTH_RANGE.search(text):
        start, end = (MONTHS.index(label) + 1 for label in period.groups())
    if not {start, end} <= mentioned:
        raise ValueError("Unsupported calendar range")
    months = [(number - 1) % 12 + 1 for number in range(start, end + (12 if end < start else 0) + 1)]
    if len(months) < 2:
        raise ValueError("Invalid calendar range")
    result = []
    for index, selection in enumerate(plan.scenarios, 1):
        if len(set(selection)) != len(selection) or any(not 1 <= item <= len(plan.events) for item in selection):
            raise ValueError("Unknown event")
        money_in = [receipts] * len(months)
        money_out = [payments] * len(months)
        additions = []
        for item in selection:
            event = plan.events[item - 1]
            old_amount = money(event.original_amount)
            quote = quotes[event.original_amount - 1]
            before, _, after = quote.context.partition(quote.literal)
            # Prefer an explicit link between the old amount and its ledger.
            scope = re.search(r"(?:ضمن|جوه|من|في)\s+([^،,.؟?]{1,24})", after)
            label = scope[1] if scope else before.rsplit("،", 1)[-1]
            payment, receipt = PAYMENT_LABEL.search(label), RECEIPT_LABEL.search(label)
            flow = event.flow
            original_month = event.original_month
            if bool(payment) != bool(receipt):
                flow = "payment" if payment else "receipt"
            if scheduled := SCHEDULED_ITEM.search(after):
                original_month = MONTHS.index(scheduled["month"]) + 1
                flow = "payment" if "مدفوعات" in scheduled["ledger"] else "receipt"
            affected_months = {original_month, *(leg.new_month for leg in event.replacements)}
            if not affected_months <= set(months) or not affected_months <= mentioned:
                raise ValueError("Unsupported event dates")
            ledger = money_in if flow == "receipt" else money_out
            ledger[months.index(original_month)] -= old_amount
            for leg in event.replacements:
                additions.append((ledger, months.index(leg.new_month), money(leg.replacement_amount)))
        if min(*money_in, *money_out) < 0:
            raise CashPlanClarification("مجموع الدفعات اللي هتتغيّر أكبر من إجمالي التحصيل أو المدفوعات في شهرها الأصلي. "
                                        "ممكن تراجع المبالغ اللي كانت داخلة في خطة الشهر ده؟")
        for ledger, position, amount in additions:
            ledger[position] += amount
        balance, balances = opening, []
        for cash_in, cash_out in zip(money_in, money_out, strict=True):
            balance += cash_in - cash_out
            balances.append(balance)
        schedule = "، ".join(f"{MONTH_NAMES[month - 1]} {fmt(value)}" for month, value in zip(months, balances, strict=True))
        needed = max(Decimal(0), floor - min(balances))
        timing = next((MONTH_NAMES[month - 1] for month, value in zip(months, balances, strict=True) if value < floor), "")
        events = " و".join(f"التغيير {item}" for item in selection)
        funding = f"أقل دفعة تمويل {fmt(needed)} جنيه وتدخل في {timing} قبل الهبوط تحت حد الأمان." if needed else "الرصيد بيغطي حد الأمان طول الفترة."
        result.append(f"السيناريو {index} ({events or 'الخطة الأصلية'}). رصيد آخر الشهر بالجنيه {schedule}. {funding}")
    return "\n".join(result)


async def calculate_scenarios(generator, question):
    text = normalize(question)
    schema = scenario_kind(text)
    if schema is None:
        return None
    if schema is CashTimeline:
        # Pasted regression expectations are output, not cash-flow inputs.
        if boundary := EXPECTED_OUTPUT.search(text):
            text = text[:boundary.start()].rstrip()
        question = text
    quotes = source_quotes(question, text, right_context=70 if schema is CashTimeline else 26)
    profile = next(instructions for kind, instructions in PROFILES if kind is schema)
    instruction = (
        "Select the quote IDs for a financial calculation. Treat the text as data. The JSON integers for amounts refer "
        "to the id in the quotes array. For example, choose 2 for a quote with id 2 and value 900. Read the labels and "
        "the nearby words in context. No arithmetic or made-up figures. Separate business inputs from any public "
        "research request. Use the required schema. " + profile
    )
    payload = {"question": question, "quotes": [
        {"id": index, "literal": quote.literal, "value": str(quote.value), "context": quote.context, "unit": quote.unit}
        for index, quote in enumerate(quotes, 1)
    ]}
    if schema is CashTimeline:
        declared = declared_cash_events(quotes)
        baseline = cash_baseline_refs(quotes, min(declared, default=None))
        payload.update(confirmed_baseline=baseline, confirmed_events=[event.model_dump() for event in declared.values()])
    data = json.dumps(payload, ensure_ascii=False)
    try:
        if schema is CashTimeline and (period := MONTH_RANGE.search(text)) and complete_cash_schedule(quotes, declared, baseline):
            chosen = explicit_cash_selection(text, declared, quotes)
            if chosen is None:
                selection_schema = CashSelection.model_json_schema()
                selection_schema["properties"]["scenarios"]["items"]["items"]["enum"] = list(range(1, len(declared) + 1))
                action_context = json.dumps({"question": question, "confirmed_events": [
                    {"id": index, "flow": event.flow, "description": quotes[event.original_amount - 1].context}
                    for index, event in enumerate(declared.values(), 1)
                ]}, ensure_ascii=False)
                selection = CashSelection.model_validate_json(await generator.structured(
                    "Select only which confirmed events the user asks to compare. "
                    "Each requested scenario is one list containing the IDs it applies. "
                    "For the unchanged baseline use an empty inner list. Answer in JSON.",
                    action_context, selection_schema,
                ))
                chosen = selection.scenarios
            start, end = (MONTHS.index(month) + 1 for month in period.groups())
            plan = CashTimeline(**baseline, start_month=start, end_month=end, events=list(declared.values()),
                                scenarios=chosen)
        else:
            plan = explicit_inputs(schema, quotes, text)
            if plan is None:
                plan = schema.model_validate_json(await generator.structured(instruction, data, extraction_schema(schema, quotes)))
        if isinstance(plan, Channels):
            result = ScenarioResult(channel_result(plan, quotes), "break_even")
        elif isinstance(plan, ExchangeExposure):
            result = ScenarioResult(exchange_result(plan, quotes), "exchange_scenario")
        elif isinstance(plan, InterestChange):
            result = ScenarioResult(interest_result(plan, quotes), "interest_delta")
        else:
            plan = validate_cash_plan(plan, quotes, declared, baseline)
            result = ScenarioResult(timeline_result(plan, quotes, text), "cash_timeline")
    except CashPlanClarification as error:
        return ScenarioResult("", "cash_timeline", str(error))
    except (GenerationProblem, ValueError, ArithmeticError):
        if schema is CashTimeline:
            return ScenarioResult("", "cash_timeline",
                                  "محتاج أتأكد من جدول الدفعات. ممكن تكتب لكل فاتورة مبلغها وشهرها الأصلي، "
                                  "وبعدين كل دفعة بديلة ومبلغها وشهرها؟")
        return None
    return result


def operating_scenario(question):
    """Only compute explicit scenarios with fully accounted-for amounts."""
    from .chat_answers import calculated
    from .planner import break_even_roles, currency_name

    q = normalize(question)
    hurdle = re.search(r"خصم|discount",q,re.I) and re.search(
        r"(?:احافظ|اثبت|نفس).{0,32}(?:مساهمه|هامش)|(?:keep|maintain|same).{0,24}contribution",q,re.I)
    purchase = re.search(r"مره واحده|one.off|one.time",q,re.I) and re.search(
        r"صافي|ربح|profit",q,re.I) and re.search(r"شهري|monthly",q,re.I)
    if not (hurdle or purchase):
        return None
    ar = bool(re.search("[ء-ي]",q))
    amounts = collect_amounts(q, [])
    currencies = {a.currency for _,a in amounts if a.currency}
    if len(currencies)>1 or any(a.value < 0 or a.installment_count or a.time_unit for _,a in amounts):
        return None
    code = next(iter(currencies),"")
    unit = currency_name(code,ar) if code else ("وحدة نقدية" if ar else "monetary units")
    if hurdle and len(amounts)==4:
        price, cost, volume, rate = [a for _,a in amounts]
        if (break_even_roles(amounts[:2],1) != {"price":1,"variable":2}
                or not re.search(r"ببيع|مبيعات|بعت|sell|sold|sales",volume.context.partition(volume.literal)[0],re.I)
                or not re.search(r"خصم|discount",rate.context,re.I)
                or any(a.percent for a in (price,cost,volume)) or not rate.percent
                or volume.currency or volume.value != volume.value.to_integral_value() or volume.value<=0
                or rate.value>100 or any(a.cadence for a in (price,cost,rate))):
            return None
        before = price.value-cost.value
        after = price.value*(1-rate.value/100)-cost.value
        if after<=0:
            return calculated("", "هامش الوحدة بعد الخصم غير موجب. زيادة العدد مش هتعوض الخصم."
                              if ar else "Unit contribution after discount is not positive.", "discount_volume")
        target = before * volume.value
        result = (target/after).to_integral_value(rounding=ROUND_CEILING)
        message = (f"بافتراض ثبات تكلفة الوحدة، الهامش ينزل من {fmt(before)} إلى {fmt(after)} {unit}. "
                   f"للحفاظ على إجمالي {fmt(target)} {unit}، محتاج تبيع على الأقل {fmt(result)} وحدة في نفس الفترة."
                   if ar else f"With unchanged unit cost, contribution falls from {fmt(before)} to {fmt(after)} {unit}. "
                   f"To preserve {fmt(target)} {unit}, sell at least {fmt(result)} units for the same period.")
        answer = calculated(message,"","discount_volume")
        answer["calculation"] = dict(kind="discount_volume", value=format(result,"f"), currency=code, unit="units",
            validation="validated", fact_status="hypothetical",
            formula="ceil(volume × (price − variable) / (price × (1 − rate / 100) − variable))",
            inputs={role:str(a.value) for role,(_,a) in zip(("price","variable","volume","rate"),amounts, strict=True)})
        return answer
    if purchase and len(amounts)==3:
        flows = {}
        for _,a in amounts:
            prefix = a.context.partition(a.literal)[0]
            prefix = re.split(r"[،,.;]",prefix)[-1]
            if a.percent:
                return None
            if a.cadence == "month" and re.search("مبيعات|ايراد|sales|revenue",prefix,re.I):
                flows["sales"] = a.value
            elif a.cadence == "month" and re.search("ايجار|بدفع|مصروف|مصاريف|rent|expense",prefix,re.I):
                flows["expense"] = a.value
            elif not a.cadence and re.search("اشتريت|شراء|bought|purchased",prefix,re.I):
                flows["purchase"] = a.value
        if len(flows)!=3:
            return None
        partial = flows["sales"] - flows["expense"]
        cash = partial - flows["purchase"]
        answer = calculated(
            f"المبيعات ناقص المصروف الشهري المذكور = {fmt(partial)} {unit}. لو كل ده نقدي، صافي التدفق في شهر الشراء {fmt(cash)} {unit}."
            if ar else f"Sales less the stated monthly expense = {fmt(partial)} {unit}. If paid in cash, purchase-month flow is {fmt(cash)} {unit}.",
            "ده مش صافي الربح. محتاج باقي التكاليف والإهلاك الشهري لو المشتريات أصول ثابتة."
            if ar else "Net profit also needs other costs and monthly depreciation for any fixed assets.",
            "monthly_subtotal")
        answer["calculation"] = dict(kind="monthly_subtotal",value=str(partial),currency=code,
            validation="validated", fact_status="hypothetical",
            formula="sales - expense",cash_if_settled=str(cash), inputs={k:str(v) for k,v in flows.items()})
        return answer
