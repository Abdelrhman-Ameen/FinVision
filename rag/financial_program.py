"""Finite, typed calculation programs. Only user span IDs and derived nodes are operands."""
from dataclasses import dataclass
from decimal import Decimal, ROUND_CEILING, localcontext
import re

from .cash_plan import fmt
from .facts import canonical


@dataclass(frozen=True)
class Quantity:
    value: Decimal
    unit: str
    ref: str


class InvalidProgram(ValueError):
    pass


class Program:
    """No Python evaluation, arbitrary constants, external I/O or model-supplied results."""
    products = {("price", "count"): "cash", ("monthly", "months"): "cash",
                ("price", "per_month"): "monthly"}
    divisions = {("cash", "monthly"): "months", ("cash", "price"): "count",
                 ("monthly", "price"): "per_month", ("cash", "count"): "price"}

    def __init__(self, facts):
        self.facts = tuple(f for f in facts if f.fact_status != "superseded")
        self.inputs = {}
        self.steps = []
        self.outputs = {}
        self.currency = ""

    def bind(self, name, fact, unit):
        expected = {"ratio": "ratio", "divisor": "ratio", "count": "count", "per_month": "count",
                    "cash": "money", "monthly": "money", "price": "money", "days": "duration"}
        if (fact not in self.facts or name in self.inputs or expected.get(unit) != fact.role
                or not fact.value.is_finite() or not 0 <= fact.value < Decimal("1e19")
                or any(v["span_id"] == fact.span_id for v in self.inputs.values())
                or (fact.currency and self.currency and fact.currency != self.currency)
                or (unit == "monthly" and fact.period_type not in {"month", "unknown"})
                or (unit == "cash" and fact.period_type in {"month", "year", "day", "week"})
                or (unit == "days" and fact.unit_basis != "day")
                or (unit in {"count", "per_month"} and fact.value != fact.value.to_integral_value())
                or (unit == "divisor") != (fact.unit_basis == "reciprocal")
                or (unit == "ratio" and not 0 <= fact.value <= 100)):
            raise InvalidProgram(name)
        self.currency = fact.currency or self.currency
        value = fact.value / 100 if unit == "ratio" else fact.value
        self.inputs[name] = dict(span_id=fact.span_id, literal=fact.literal, unit=unit,
                                 value=str(value), period=fact.period_type, status=fact.fact_status)
        return Quantity(value, unit, name)

    def op(self, name, a, b=None):
        if len(self.steps) >= 64:
            raise InvalidProgram("step limit")
        with localcontext() as ctx:
            ctx.prec = 38
            if name == "complement" and a.unit == "ratio" and 0 <= a.value <= 1:
                value, unit = 1 - a.value, "ratio"
            elif name == "accepted" and a.unit == "divisor" and a.value > 1:
                value, unit = a.value - 1, "divisor"
            elif name == "ceil" and a.unit in {"count", "months", "per_month"}:
                value, unit = a.value.to_integral_value(rounding=ROUND_CEILING), a.unit
            elif b is None:
                raise InvalidProgram(name)
            elif name in ("add", "sub") and a.unit == b.unit:
                value, unit = (a.value + b.value if name == "add" else a.value - b.value), a.unit
            elif name == "mul" and (b.unit in {"ratio", "divisor"} or (a.unit, b.unit) in self.products):
                value, unit = a.value * b.value, self.products.get((a.unit, b.unit), a.unit)
            elif name == "div" and b.value > 0 and (b.unit in {"ratio", "divisor"} or (a.unit, b.unit) in self.divisions):
                value, unit = a.value / b.value, self.divisions.get((a.unit, b.unit), a.unit)
            else:
                raise InvalidProgram(name)
        if not value.is_finite() or abs(value) > Decimal("1e28"):
            raise InvalidProgram("out of bounds")
        ref = f"step{len(self.steps)+1}"
        self.steps.append(dict(id=ref, op=name, args=[a.ref]+([b.ref] if b else []), unit=unit, value=str(value)))
        return Quantity(value, unit, ref)

    def result(self, name, q):
        self.outputs[name] = dict(ref=q.ref, value=fmt(q.value).replace(",", ""), unit=q.unit)
        return fmt(q.value)

    def report(self, kind, text, assumption, ask=""):
        return dict(schema="finvision.reasoning.v2", kind=kind, inputs=self.inputs, steps=self.steps,
                    outputs=self.outputs, currency=self.currency, text=text, assumption=assumption, ask=ask)


def one(facts, before="", after=""):
    found = [f for f in facts if (before and re.search(before, f.left, re.I))
             or (after and re.search(after, f.right, re.I))]
    if len(found) != 1:
        raise InvalidProgram("ambiguous binding")
    return found[0]


def payback(p, money, additions, ar):
    fee = one(money, r"اشتراك|subscription|per (?:seat|user)|fee")
    initial = one([f for f in money if f.period_type != "month"], r"استثمار|تطوير|upfront|initial|development", r"^.{0,10}(?:تطوير|تاسيس|upfront|initial)")
    recurring = one([f for f in money if f not in (fee, initial)], ".*")
    if (fee.period_type != "month" or recurring.period_type != "month"
            or not re.search(r"شهريا|كل شهر|monthly|per month|each month", additions.left[-15:] + additions.right)
            or not re.search(r"جديد|بيزيد|اضيف|additional|add|new", additions.left[-20:] + additions.right)):
        raise InvalidProgram("monthly additions")
    price = p.bind("subscription", fee, "price")
    upfront = p.bind("initial", initial, "cash")
    cost = p.bind("overhead", recurring, "monthly")
    added = p.bind("new_customers", additions, "per_month")
    if min(price.value, upfront.value, added.value) <= 0:
        raise InvalidProgram("positive inputs")
    balance = -upfront.value
    schedule = []
    for month in range(1, 121):
        active = added.value * month
        revenue = active * price.value
        balance += revenue - cost.value
        if max(abs(balance), revenue) > Decimal("1e28"):
            raise InvalidProgram("cohort bounds")
        schedule.append(dict(month=month, active=str(active), revenue=str(revenue), balance=str(balance)))
        if balance >= 0:
            break
    crossed = balance >= 0
    p.steps.append(dict(id="step1", op="cohort_payback", args=list(p.inputs), unit="months",
                        value=str(month) if crossed else None, schedule=schedule))
    if crossed:
        p.result("payback", Quantity(Decimal(month), "months", "step1"))
        text = (f"أول شهر يغطي فيه التحصيل المتراكم تكاليف التأسيس والتشغيل هو الشهر {month}. الرصيد وقتها {fmt(balance)}."
                if ar else f"First cumulative payback is month {month}. Balance at that point is {fmt(balance)}.")
    else:
        text = "التكلفة مش هتتغطى خلال فترة المحاكاة البالغة 120 شهر." if ar else "No payback within the 120-month horizon."
    return p.report("cohort_payback", text,
                    "بداية بدون عملاء، كل عميل جديد بيدفع من شهر انضمامه ويستمر، والمصاريف الشهرية ثابتة وبنفس العملة."
                    if ar else "Start from zero. Customers pay from signup with no churn, flat overhead and one currency.",
                    "فيه إلغاءات أو تكلفة إضافية لكل عميل؟" if ar else "Any churn or extra cost per customer?")


def equity(p, money, share, ar):
    amount = one(money, r"(?:هيدفع|استثمار|هيحط|هيضخ|invest|inject|pay|offer).{0,15}$")
    paid = p.bind("investment", amount, "cash")
    fraction = p.bind("ownership", share, "ratio")
    if not 0 < fraction.value < 1 or paid.value <= 0:
        raise InvalidProgram("equity share")
    post = p.op("div", paid, fraction)
    pre = p.op("sub", post, paid)
    a, b = p.result("post_money", post), p.result("pre_money", pre)
    return p.report("equity",
                    f"لو المبلغ هيدخل الشركة مقابل حصة جديدة، التقييم الضمني بعد التمويل {a} وقبله {b}. راجع الديون وحقوق الإدارة واستمرار الأرباح قبل الحكم على عدالة العرض."
                    if ar else f"For newly issued equity the implied post-money value is {a} and pre-money is {b}. Check debt, control and sustainable earnings before judging fairness.",
                    "ده تقييم ضمني لحصة بعد التمويل. لو الشريك بيشتري منك، الشركة مش هتستلم المبلغ وطرح المبلغ مش مناسب."
                    if ar else "Assumes post-financing ownership. A secondary sale brings no cash into the company and the subtraction does not apply.",
                    "الفلوس هتدخل حساب الشركة ولا هتستلمها أنت؟" if ar else "Is the money going to the business or a selling owner?")


def cash_cycle(p, durations, ar):
    inventory = p.bind("inventory", one(durations, "مخزون|inventory|dio"), "days")
    collection = p.bind("collection", one(durations, "تحصيل|عملا|receivable|collection|dso"), "days")
    payment = p.bind("payment", one(durations, "مورد|payable|supplier|dpo"), "days")
    cycle = p.op("sub", p.op("add", inventory, collection), payment)
    days = p.result("cash_cycle", cycle)
    return p.report("cash_cycle",
                    f"دورة تحويل النقد {days} يوم. راجع مدة بقاء المخزون والتحصيل مقابل مهلة المورد."
                    if ar else f"Cash conversion cycle is {days} days. Check inventory and collections against supplier terms.",
                    "بافتراض إن المتوسطات تخص نفس فترة التشغيل. حساب المبلغ المطلوب يحتاج التدفقات اليومية."
                    if ar else "Same operating window. The cash amount requires daily flows.")


def calculate(question, facts):
    """Compile independently labelled relations. Conflicts and missing operands abstain."""
    text = canonical(question)
    ar = bool(re.search("[ء-ي]", text))
    p = Program(facts)
    bind, op, show = p.bind, p.op, p.result
    money = [f for f in p.facts if f.role == "money"]
    rates = [f for f in p.facts if f.role == "ratio"]
    counts = [f for f in p.facts if f.role == "count"]
    if len({f.currency for f in money if f.currency}) > 1 or any(f.value < 0 for f in facts):
        return None
    durations = [f for f in p.facts if f.role == "duration"]
    if len(durations) == len(p.facts) == 3 and re.search("دوره|تحويل النقد|cash cycle|cash conversion|ccc", text):
        return cash_cycle(p, durations, ar)
    if (len(money) == 3 and len(counts) == 1 and re.search("اشتراك|subscription", text)
            and re.search("ارجع|استرد|اغطي|تعادل|payback|recover|break.even", text)):
        if rates or durations or re.search("الغاء|انسحاب|تسرب|متغير|churn|cancel|variable", text):
            raise InvalidProgram("unsupported cohort terms")
        return payback(p, money, counts[0], ar)
    if len(rates) == 1 and money and re.search("شريك|مستثمر|equity|stake|partner", text) and re.search(
            "حصه|من الشركه|شراكه|equity|stake|ownership", text):
        return equity(p, money, rates[0], ar)
    if (len(money) == 2 and not rates and not counts and re.search("ايجار|تاجير|اجر|rent|lease", text)
            and re.search("اشتري|شراء|buy|purchase", text)):
        rent = bind("rent", one([f for f in money if f.period_type == "month"], ".*"), "monthly")
        price = bind("purchase", one([f for f in money if f.period_type != "month"],
                                     "اشتر|شراء|buy|purchas", "شراء|to buy|purchase"), "cash")
        months = show("equivalent_months", op("div", price, rent))
        return p.report("rent_buy",
            f"ثمن الشراء يعادل إيجار {months} شهر. قارن مدة الاستخدام المتوقعة بالمدة دي." if ar else
            f"The purchase price equals {months} months of rent. Compare that with the expected use period.",
            "مقارنة بسيطة بافتراض ثبات الإيجار، قبل الصيانة وقيمة إعادة البيع وتكلفة تجميد السيولة." if ar else
            "Flat rent, before maintenance, resale value and the cost of tying up cash.",
            "متوقع تستخدم المعدات كام شهر؟" if ar else "How many months do you expect to use it?")
    if (len(rates) == 1 and len(money) == 2 and not counts and
            re.search("مصنعيه|شغل الايد|اجر العمل|labor|labour", text)):
        cost = bind("parts", one(money, "تكلف|شراء|اشتريت|cost|paid for"), "cash")
        total = bind("invoice", one(money, "من العميل|اجمالي|فاتوره|حصلت|قبضت|invoice|charged|received"), "cash")
        rate = bind("share", rates[0], "ratio")
        labor = op("sub", total, cost)
        if labor.value < 0:
            return None
        payout = op("mul", labor, rate)
        remainder = op("sub", labor, payout)
        a, b, c = show("difference", labor), show("commission", payout), show("remaining", remainder)
        return p.report("commission",
            f"الفرق بين الفاتورة وتكلفة القطع {a}. لو الفرق كله مصنعية، نصيب الفني {b} والمتبقي ليك {c} قبل أي مصاريف تانية."
            if ar else f"The difference is {a}. If all of it is labor, the commission is {b} and you retain {c} before other expenses.",
            "بافتراض بيع القطع بسعر التكلفة دون أي رسوم إضافية." if ar else "Parts billed at cost, without extra fees.",
            "كام قيمة المصنعية المسجلة لوحدها في الفاتورة؟" if ar else "What labor charge was actually invoiced?")
    if (len(counts) == 2 and money and not rates and re.search("refund|مردود|رديت|رجعت|استرد", text)
            and not re.search("جزئي|partial|بعض الثمن", text)):
        returned = one(counts, r"(?:رديت|رجعت|استرد|refund|returned).{0,16}$", r"^.{0,18}(?:طلبوا|refund|استرد|رجع)")
        total = next(f for f in counts if f != returned)
        if returned.value > total.value:
            raise InvalidProgram("returns exceed sales")
        price = one(money, r"(?:سعر|الواحده|للفرد|اشتراك|الكورس|للطالب|each|per |price).{0,14}$", r"^.{0,6}(?:للفرد|للطالب|each|per )")
        units = op("sub", bind("sold", total, "count"), bind("refunded", returned, "count"))
        net = op("mul", bind("unit_price", price, "price"), units)
        for i, f in enumerate(money):
            if f == price:
                continue
            if not re.search(r"دفع|اعلان|تكاليف|صرف|للمنصه|تجهيز|cost|spent|paid|expense|advert", f.left[-18:]+" "+f.right[:14]):
                return None
            net = op("sub", net, bind(f"expense_{i}", f, "cash"))
        a, b = show("net_units", units), show("net_receipts", net)
        return p.report("refunds", f"بعد رد الفلوس، المتبقي {a} اشتراك أو وحدة مدفوعة. الصافي بعد المصاريف المذكورة {b}."
                        if ar else f"{a} paid units remain. Net receipts after the stated expenses are {b}.",
                        "بافتراض رد الثمن بالكامل، وسعر موحّد وتحصيل كل الباقي بنفس العملة." if ar else
                        "Full refunds, uniform price and all other payments received in one currency.")
    if len(rates) == 1 and len(money) == 2 and re.search(r"شحن|shipping|freight", text) and re.search(
            "رفض|ترفض|مرتجع|reject|returned", text):
        ad = bind("acquisition", one(money, "اعلان|تسويق|marketing|acquisition|ad cost"), "price")
        shipping = bind("failed_delivery", one(money, "شحن|shipping|freight"), "price")
        if rates[0].unit_basis == "reciprocal":
            group = bind("orders_per_rejection", rates[0], "divisor")
            cost = op("div", op("add", op("mul", ad, group), shipping), op("accepted", group))
        else:
            rejected = bind("rejection_rate", rates[0], "ratio")
            if rejected.value == 1:
                raise InvalidProgram("zero_deliveries")
            cost = op("div", op("add", ad, op("mul", shipping, rejected)), op("complement", rejected))
        a = show("cost_before_success_shipping", cost)
        return p.report("delivery", f"الإعلان وشحن المرتجعات بيكلفوا {a} لكل طلب ناجح. أضف شحن الطلب الناجح لو عليك."
                        if ar else f"Advertising and returns cost {a} per delivered order before successful shipping.",
                        "بافتراض إن تكلفة الإعلان لكل طلب وارد والشحن المذكور للطلب المرفوض فقط." if ar else
                        "Ad cost per incoming order and shipping charged only on rejections.",
                        "بتدفع كام على توصيل الطلب الناجح؟" if ar else "What is your shipping cost on a successful delivery?")
    if (len(rates) == 2 and len(money) == 3 and not counts and not durations
            and sum(f.value for f in rates)==100 and re.search("اغطي|تعادل|break.even|cover", text)):
        fixed = one(money, "ثابت|ايجار|عماله|fixed|rent", "^في الشهر|^شهريا|^per month")
        prices = [f for f in money if f != fixed]
        if sum(f.value for f in rates) != 100 or re.search("متغير|variable", text):
            raise InvalidProgram("incomplete mix")
        weighted = []
        available = list(prices)
        for i, rate in enumerate(rates):
            def labels(s):
                return {w.removeprefix("ال") for w in re.findall(r"\w{3,}", s)}
            tokens = labels(re.split("[.،,]", rate.right)[0]) - {"عملاء","زباين","منهم","فيه","the","and"}
            matching = [f for f in available if tokens & labels(f.left.split("،")[-1])]
            if len(matching) != 1:
                raise InvalidProgram("match each tier to its share")
            price = matching[0]
            available.remove(price)
            weighted.append(op("mul", bind(f"price{i}", price, "price"), bind(f"share{i}", rate, "ratio")))
        avg = op("add", *weighted)
        quantity = op("ceil", op("div", bind("fixed", fixed, "monthly"), avg))
        a, b = show("average_price", avg), show("minimum_volume", quantity)
        return p.report("mix", f"متوسط سعر البيع المرجّح {a}. لتغطية المبلغ المذكور وحده تحتاج حوالي {b} عملية شهريًا."
                        if ar else f"Weighted price is {a}. About {b} sales per month cover the stated costs alone.",
                        "تقدير بافتراض ثبات المزيج وعدم وجود تكلفة إضافية لكل عملية. التعادل الفعلي يعتمد على هامش المساهمة."
                        if ar else "Fixed sales mix and no extra variable costs. Actual break-even depends on contribution margin.",
                        "كام التكلفة المتغيرة لكل نوع خارج المصاريف دي؟" if ar else "What extra variable cost applies per service?")
    return None
