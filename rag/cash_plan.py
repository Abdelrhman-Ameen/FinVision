"""Cash planning from amounts supplied by the user. No external market figures are involved."""
import re
from decimal import Decimal, ROUND_CEILING


TRANSLATION = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹أإآىة٫٬", "01234567890123456789ااايه.,")
SCALES = {"الف": 1000, "الاف": 1000, "مليون": 1000000, "ملايين": 1000000, "مليار": 1000000000}
NUMBER = r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
AMOUNT = rf"(?P<amount>{NUMBER})\s*(?P<scale>ملايين|مليون|مليار|الاف|الف)?|(?P<one>مليون|مليار|الف)"
INCOME = r"(?:اجمالي\s+)?(?:ايراداتي|ايرادات|الايرادات|ايرادي|مبيعاتي|مبيعات|المبيعات|دخلي(?: الشهري| السنوي)?|بكسب|بدخل)"
SPENDING = r"(?:مصاريفي|مصروفاتي|مصروفات|المصروفات|المصاريف|مصروفي|بصرف|تكاليفي)"
GOAL = r"(?:تكلفه (?:التوسع|الفرع(?: الجديد)?)|ميزانيه التوسع|التوسع (?:هيكلفني|هيكلف|محتاج)|محتاج اجمع)"
EXPANSION = re.compile(r"توسع|اوسع|فرع جديد|اجمع|ادخر|اوفر")
MONTHLY = re.compile(r"شهري|كل شهر|في الشهر|بالشهر")
YEARLY = re.compile(r"سنوي|كل سنه|في السنه|بالسنه")
MONTHS = re.compile(r"(?:خلال|في خلال|علي مدار)\s+(\d+)\s*(?:شهور|اشهر|شهر)\b")
CURRENCIES = {"جنيه": "جنيه", "دولار": "دولار", "ريال": "ريال", "درهم": "درهم", "يورو": "يورو"}
FINANCIAL_GOAL_PROMPT = "تحب أحسب إيه من الرقم ده؟"
FINANCIAL_INPUT = re.compile(
    rf"(?:{INCOME}|{SPENDING}|ارباحي|صافي الربح|رصيدي)\s*"
    rf"(?:(?:حوالي|بتساوي|هي|هو)\s+|[:=]\s*)?(?:{AMOUNT})"
    rf"(?:\s*(?:{'|'.join(CURRENCIES)})\b)?"
    r"(?:\s+(?:شهريا|سنويا|كل شهر|في الشهر|كل سنه|في السنه))?"
)
USD_UNIT = r"(?:دولار(?: امريكي)?|usd|\$)"
EGP_UNIT = r"(?:جنيه(?: مصري)?|egp)"
FX_RATE = re.compile(
    rf"(?P<label>سعر\s+(?:الدولار(?:\s+مقابل\s+الجنيه)?|التحويل|الصرف)|"
    rf"(?:الدولار|1\s*{USD_UNIT})\s*(?=ب|=|يساوي))\s*(?:[:=]|يساوي\s+|ب\s*)?\s*"
    rf"(?P<rate>{NUMBER})(?:\s*{EGP_UNIT})?(?![\w.,%٪])",
    re.I,
)
USD_INFLOW = re.compile(
    rf"\b(?:ربح|ارباح|مكسب|دخل|ايراد)(?:\s+(?:اضافي|متغير|شهري|سنوي))*\s+(?:من\s+)?"
    rf"(?P<low>{NUMBER})(?:\s*(?P<low_scale>الف|الاف|مليون))?(?:\s*(?P<low_unit>{USD_UNIT}))?"
    rf"(?:\s*(?:الي|لحد|ل|[-–])\s*(?P<high>{NUMBER})(?:\s*(?P<high_scale>الف|الاف|مليون))?)?"
    rf"\s*{USD_UNIT}(?!\w)",
    re.I,
)
PROFIT_QUESTION = re.compile(
    r"\b(?:بخسر|هخسر|خسران|بكسب|هكسب|كسبان|الربح|الخساره|الصافي|صافي|الفائض|العجز|المتبقي)\b"
)


def normalize(text):
    return re.sub(r"[\u064b-\u0652ـ]", "", text.translate(TRANSLATION))


def is_financial_input(text):
    return bool(FINANCIAL_INPUT.fullmatch(normalize(text).strip().rstrip(" .!؟?")))


def read_amount(text, label):
    pattern = rf"(?:^|(?<!\w)و?)(?:{label})\s*(?:(?:حوالي|بتساوي|هي|هو)\s+|[:=]\s*)?(?:{AMOUNT})(?![\w٪%]|[.,]\d)"
    matches = list(re.finditer(pattern, text))
    if len(matches) != 1:
        return None
    m = matches[0]
    # A range or fraction needs clarification before it can be used as a single amount.
    if re.match(r"\s*(?:[-–/+%٪]|الي\s+\d|لحد\s+\d|و\s*(?:نص|ربع|تلت|\d))", text[m.end():]):
        return None
    if m["amount"] and len(m["amount"].replace(",", "")) > 17:
        return None
    return Decimal(m["amount"].replace(",", "") if m["amount"] else 1) * SCALES.get(m["scale"] or m["one"], 1)


def target_in_reply(text):
    target = read_amount(text, GOAL)
    if target is None and re.match(rf"^(?:{NUMBER}|مليون|الف)\b", text):
        target = read_amount("محتاج اجمع " + text, GOAL)
    return target


def fmt(value):
    return f"{value:,.2f}".rstrip("0").rstrip(".")


def profit_with_exchange_rate(question, previous):
    """Calculate a net range from EGP cash flow and a separately stated USD inflow."""
    current = normalize(question).strip()
    rate_reply = FX_RATE.fullmatch(current.rstrip(" .!"))
    base = current
    if rate_reply:
        base = next((normalize(item) for item in reversed(previous)
                     if not FX_RATE.fullmatch(normalize(item).strip().rstrip(" .!"))), "")
    elif not PROFIT_QUESTION.search(current):
        return None

    foreign = list(USD_INFLOW.finditer(base))
    income, costs = read_amount(base, INCOME), read_amount(base, SPENDING)
    remainder = USD_INFLOW.sub("", FX_RATE.sub("", base), count=1)
    if (len(foreign) != 1 or income is None or costs is None or not re.search(EGP_UNIT, remainder, re.I)
            or not PROFIT_QUESTION.search(base) or re.search(USD_UNIT, remainder, re.I)
            or re.search(r"ريال|درهم|يورو|\beur\b|\bsar\b|\baed\b", base, re.I)):
        if rate_reply:
            return "", "هنستخدم سعر التحويل ده في أنهي حسبة؟", "exchange_rate"
        return None
    monthly, yearly = bool(MONTHLY.search(base)), bool(YEARLY.search(base))
    if monthly and yearly or re.search(r"اسبوعي|كل اسبوع|يومي|كل يوم", base):
        return "", "الدخل والمصاريف والربح الإضافي يخصوا نفس الفترة؟", "surplus"

    if rate_reply:
        rates = {Decimal(rate_reply["rate"].replace(",", ""))}
    else:
        rates = {Decimal(match["rate"].replace(",", "")) for match in FX_RATE.finditer(base)
                 if not re.match(r"\s*[؟?]", base[match.end():])}
    if len(rates) != 1 or min(rates) <= 0:
        return "", "هتحسب كل دولار بكام جنيه مصري؟", "surplus"
    rate, = rates
    flow, = foreign
    low_scale = flow["low_scale"] or (flow["high_scale"] if not flow["low_unit"] else None)
    lower = Decimal(flow["low"].replace(",", "")) * SCALES.get(low_scale, 1)
    upper = Decimal(flow["high"].replace(",", "")) * SCALES.get(flow["high_scale"], 1) if flow["high"] else lower
    if upper < lower:
        return "", "أكدلي أقل وأعلى مبلغ بالدولار عشان أحسب النطاق.", "surplus"

    net = income - costs
    first, last = net + lower * rate, net + upper * rate
    period = "شهريًا" if monthly else "سنويًا" if yearly else "في الفترة المذكورة"
    if first > 0:
        outcome = "بتكسب"
    elif last < 0:
        outcome = "بتخسر"
    elif first == last == 0:
        outcome = "الإيراد بيغطي المصاريف بالضبط"
    else:
        outcome = "النتيجة بتتغير حسب مبلغ الربح بالدولار"
    quoted_range = fmt(lower) if lower == upper else f"{fmt(lower)} إلى {fmt(upper)}"
    net_range = fmt(first) if first == last else f"{fmt(first)} إلى {fmt(last)}"
    if re.search(r"شامل|متضمن|داخل (?:في|ضمن)|محسوب (?:ضمن|مع)", base):
        caveat = "الربح بالدولار داخل في الإيراد اللي ذكرته، ولا مبلغ إضافي؟"
        return "", caveat, "surplus"
    answer = (
        f"{outcome} لو الربح بالدولار بيتضاف على الإيراد اللي ذكرته. "
        f"قبل إضافته، الصافي {fmt(income)} − {fmt(costs)} = {fmt(net)} جنيه. "
        f"الربح من الدولار {quoted_range} دولار على سعر {fmt(rate)} جنيه للدولار، "
        f"يعني {fmt(lower * rate)}" + (f" إلى {fmt(upper * rate)}" if upper != lower else "") + " جنيه. "
        f"الصافي بعد الإضافة {net_range} جنيه {period}."
    )
    return answer, "لو مبلغ الدولار محسوب بالفعل ضمن الإيراد، الصافي يفضل " + fmt(net) + " جنيه.", "surplus"


def cash_plan(question, previous):
    current = normalize(question)
    base = current
    goal = read_amount(current, GOAL)
    income, costs = read_amount(base, INCOME), read_amount(base, SPENDING)
    if income is None or costs is None:
        # Only accept standalone answers to the financing and period questions we ask.
        if not (target_in_reply(current) is not None or MONTHS.search(current) or
                re.fullmatch(r"(?:الاتنين |الارقام )?(?:شهري[اه]?|سنوي[اه]?)[ .!؟]*", current)):
            return None
        details = []
        for earlier in reversed(previous):
            msg = normalize(earlier)
            if read_amount(msg, INCOME) is not None and read_amount(msg, SPENDING) is not None and EXPANSION.search(msg):
                base = " ".join([msg, *reversed(details), current])
                income, costs = read_amount(msg, INCOME), read_amount(msg, SPENDING)
                goal = next((v for part in [current, *details, msg] if (v := target_in_reply(part)) is not None), None)
                break
            if target_in_reply(msg) is None and not MONTHS.search(msg) and not re.fullmatch(r"(?:الارقام |الاتنين )?(?:شهري[اه]?|سنوي[اه]?)[ .!؟]*", msg):
                return None
            details.append(msg)
    if income is None or costs is None or not EXPANSION.search(base):
        return None

    units = [unit for keyword, unit in CURRENCIES.items() if keyword in base]
    monthly, yearly = bool(MONTHLY.search(base)), bool(YEARLY.search(base))
    unit = " " + units[0] if len(units) == 1 else ""
    net = income - costs
    if len(units) > 1 or (monthly and yearly):
        return "الأرقام فيها أكتر من عملة أو فترة. الدخل والمصاريف لكل شهر كام بنفس العملة؟", ""
    if re.search(r"صافي|بعد (?:خصم )?(?:المصاريف|المصروفات|التكاليف)", base):
        return "المبلغ اللي بتكسبه صافي بعد خصم المصاريف دي بالفعل؟ لو آه نبدأ من الصافي المتاح للتوسع عشان ما نخصمش المصاريف مرتين.", ""

    period = "في الشهر" if monthly else "في السنة" if yearly else "في الفترة دي"
    condition = "لو الدخل قبل المصاريف والرقمين لنفس الفترة، "
    amount = fmt(abs(net)) + unit
    if net == 0:
        result = condition + "الدخل مغطي المصاريف بالضبط. مفيش فائض من الأرقام دي لتمويل التوسع."
    elif net < 0:
        result = condition + f"المصاريف أعلى من الدخل بـ {amount} {period}. أول خطوة تغطية العجز ده."
    else:
        result = condition + f"الفائض {fmt(income)} − {fmt(costs)} = {amount} {period}."
    duration = MONTHS.search(base)
    if duration and int(duration[1]) == 0:
        return result, "الفترة المستهدفة لازم تكون أكبر من صفر. عايز تجمع مبلغ التوسع في كام شهر؟"
    if goal and (monthly or yearly) and duration:
        months = int(duration[1])
        saved = Decimal(0)
        if re.search(r"متحوش|محوش|مدخر", base):
            savings = re.search(rf"(?:عندي|معايا|محوش|مدخر)\s+({NUMBER}(?:\s*(?:الف|الاف|مليون))?)"
                                r"(?:\s+(?:جنيه|ريال|دولار|درهم|يورو))?\s+(?:متحوش|محوش|مدخر)", base)
            if not savings:
                return None
            saved = read_amount("رصيدي " + savings[1], "رصيدي")
            if saved is None:
                return None
        remaining = max(Decimal(0), goal - saved)
        saving = (remaining / months).quantize(Decimal(".01"), rounding=ROUND_CEILING)
        monthly_costs = costs if monthly else costs / 12
        monthly_net = net if monthly else net / 12
        gap = max(Decimal(0), saving - monthly_net)
        if yearly:
            result += " هنقسم أرقام السنة على 12 بافتراض إن الدخل والمصاريف متوزعين بالتساوي."
        start = f"بعد خصم المدخرات {fmt(saved)}{unit}،" if saved else "لو هتبدأ من صفر،"
        result += (f" {start} عشان تجمع {fmt(remaining)}{unit} خلال {months} شهر، محتاج تحوش {fmt(saving)}{unit} شهريًا."
                   f" مع ثبات المصاريف، الدخل الشهري المطلوب {fmt(monthly_costs + saving)}{unit}.")
        result += f" يعني محتاج تزود الفائض الشهري {fmt(gap)}{unit}." if gap else " الفائض الحالي يغطي المستهدف لو متاح كله للادخار."
        return result, "الحساب بيفترض إن الدخل اتحصّل والمصاريف تشمل كل المدفوعات."
    if goal and net > 0 and (monthly or yearly):
        periods = (goal / net).to_integral_value(rounding=ROUND_CEILING)
        return result + f" لو هتبدأ من صفر وهتدخر الفائض كله بعد التحصيل، تقدر تجمع {fmt(goal)}{unit} في {fmt(periods)} {'شهر' if monthly else 'سنة'} تقريبًا.", ""
    ask = []
    if not (monthly or yearly):
        ask.append("الأرقام دي شهرية ولا سنوية؟")
    if goal is None:
        ask.append("التوسع محتاج كام")
    if not duration:
        ask.append("وعايز تجمعه في قد إيه؟" if goal is None else "عايز تجمع المبلغ في قد إيه؟")
    return result, " ".join(ask).rstrip("؟") + "؟" if ask else ""
