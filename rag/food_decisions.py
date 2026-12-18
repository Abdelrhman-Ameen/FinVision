"""Match expansion and food-service decisions to practical evidence."""

import re

from rag.data_tools.rag_library import searchable

from .cash_plan import fmt, normalize
from .generation import AnswerBlock, Draft
from .planner import collect_amounts, currency_name, normalize_amounts
from .indicators import has_phrase


FOOD = ("مطعم", "مطاعم", "المطعم", "المطاعم", "لمطعم", "للمطعم", "لمطاعم", "للمطاعم",
        "فراخ", "فرايد تشيكن", "تشيكن", "دواجن", "كافيه",
        "restaurant", "restaurants", "fried chicken", "chicken shop", "cafe")
PROFIT = ("بتكسب", "بيكسب", "تكسب", "ربح", "أرباح", "ربحية", "مربح", "مربحة", "هامش",
          "نقطة التعادل", "المكسب", "break even", "profitable", "profitability", "profit", "margin")
BRANCH = ("فرع", "فروع", "أتوسع", "توسع", "افتتاح", "أفتح", "مكان جديد", "location", "branch", "expansion", "expand")
PROFIT_SOURCES = ("food-menu-margin", "food-break-even", "food-standard-cost")
BRANCH_SOURCES = ("food-location-demand", "food-break-even", "food-standard-cost")
EXPANSION_SOURCES = BRANCH_SOURCES[:2]
BRANCH_OPENING = (
    "أفتح فرع", "أفتح الفرع", "نفتح فرع", "نفتح الفرع", "يفتح فرع", "تفتح فرع",
    "فتح فرع", "افتتاح فرع", "افتتاح الفرع", "التوسع بفروع",
    "open a branch", "open another branch", "open a new branch", "open a second branch",
    "opening a branch", "opening a new branch", "opening a second branch",
    "open a new location", "opening a new location",
)


def food_route(question: str) -> str | None:
    normalized = searchable(question)
    if not has_phrase(normalized, FOOD):
        return None
    if has_phrase(normalized, PROFIT):
        return "profit"
    if has_phrase(normalized, BRANCH):
        return "branch"
    return None


def decision_route(question: str) -> str | None:
    if route := food_route(question):
        return route
    if has_phrase(searchable(question), BRANCH_OPENING):
        return "business_expansion"
    normalized = searchable(question)
    shop = has_phrase(normalized, ("محل", "محلات", "متجر", "shop", "store", "boutique"))
    feasibility = has_phrase(normalized, ("بتكسب", "بيكسب", "تكسب", "ربحية", "مربح", "مربحة", "profitable", "profitability",
        "هيكسب", "هيجيب فلوس", "يكسب", "هكسب", "مكسب", "يجيب همه", "يجيب همّه", "يسوى",
        "worth opening", "worth it", "make money", "break even", "break-even",
    ))
    specific_evidence = has_phrase(normalized, ("دراسة", "تقرير", "بيانات فعلية", "أرباح فعلية", "study", "survey", "reported earnings"))
    if shop and feasibility and not specific_evidence:
        return "retail_feasibility"
    return None


def search_profile(route: str | None, country: str) -> tuple[tuple[str, ...], str, str | None]:
    if route is None:
        return (), "", None
    if route in {"business_expansion", "retail_feasibility"}:
        return EXPANSION_SOURCES, "market demand competitor analysis site selection break even fixed variable costs", None
    anchors = PROFIT_SOURCES if route == "profit" else BRANCH_SOURCES
    if country != "EGY":
        anchors = tuple(key for key in anchors if not key.startswith("eg-"))
    if route == "profit":
        return anchors, "restaurant menu engineering recipe cost break even variable costs", "price-change"
    return anchors, "restaurant location demand pilot orders competitive analysis break even", "branch"


def decision_brief(route: str | None, question: str, records: list[dict], draft: Draft | None = None) -> Draft | None:
    if route not in {"business_expansion", "retail_feasibility"}:
        return food_brief(route, question, records, draft)
    numbers = {record["id"]: index for index, record in enumerate(records, 1)}
    if not all(key in numbers for key in EXPANSION_SOURCES):
        return None
    demand, break_even = [numbers[key] for key in EXPANSION_SOURCES]
    if draft and draft.status != "insufficient":
        cited = {number for block in draft.blocks for number in block.citations}
        body = " ".join(block.text for block in draft.blocks if break_even in block.citations)
        calculation = "÷" in body or has_phrase(
            searchable(body), ("اقسم", "مقسوم", "مقسومة", "بقسمة", "تقسم", "divide", "divided by")
        )
        if {demand, break_even} <= cited and calculation:
            return None
    if re.search(r"[\u0621-\u064A]", question):
        market = "ابدأ بمقارنة المناطق المرشحة. شوف العملاء المحتملين فين، بيوصلوا للمكان إزاي، وبيشتروا من مين وبكام. اتكلم مع عملاء في كل منطقة أو اعمل تجربة بيع صغيرة قبل ما تلتزم بالإيجار."
        costs = "احسب الإيجار والمرتبات الثابتة وباقي مصاريف الفرع الشهرية. اطرح التكلفة المتغيرة من صافي سعر البيع عشان تعرف هامش كل عملية بيع. لو الهامش موجب، اقسم مصاريف الشهر الثابتة عليه عشان تعرف محتاج كام عملية بيع للتعادل. قارنها بالطلب اللي قسته، واحسب تكلفة تجهيز الفرع لوحدها."
        missing = "حدّد المناطق اللي بتقارن بينها وقدّر حجم المبيعات الجديدة بعد استبعاد الطلبات اللي هتتنقل من الفرع الحالي. لو معاك الإيجار المتوقع ومتوسط سعر البيع والتكلفة المتغيرة، نقدر نحسب التعادل لكل مكان."
    else:
        market = "Compare candidate locations on customer demand, accessibility, competitor prices, and available alternatives. Interview customers or run a small sales pilot before committing to a lease."
        costs = "Add up monthly fixed costs such as rent and salaries. Subtract variable cost from the net selling price to get contribution per sale. If it is positive, divide monthly fixed costs by it to estimate break-even sales volume. Compare that volume with measured demand and budget opening costs separately."
        missing = "Share candidate locations, expected monthly fixed costs, and contribution per sale to compare the locations."
    if route == "retail_feasibility":
        if re.search(r"[ء-ي]", question):
            market = "كثرة الناس حوالين المحل مؤشر يستاهل الاختبار. جرب تعرض عينة من البضاعة بسعر البيع الحقيقي في المنطقة قبل ما تلتزم بإيجار، وسجل كام واحد اشترى واشترا بكام."
            costs = "احسب اللي بيفضل من متوسط الفاتورة بعد تكلفة البضاعة وأي مصروف بيتغير مع البيع. لو الهامش موجب، اقسم مصاريف الشهر الثابتة عليه عشان تعرف محتاج كام فاتورة في الشهر للتعادل. قارن العدد بالمبيعات اللي شفتها في التجربة."
            missing = "متوقع تدفع كام إيجار ومصاريف ثابتة في الشهر؟ ومتوسط الفاتورة وتكلفة بضاعتها هيبقوا كام؟"
        else:
            market = "Test demand with a small assortment at the prices you intend to charge. Track purchases and basket size in the proposed area before signing a lease."
            costs = "Subtract the cost of the goods and other variable costs from the average basket price. If that contribution is positive, divide monthly fixed costs by it to find the number of transactions needed to break even."
            missing = "What monthly fixed costs, average basket price and merchandise cost do you expect?"
    return Draft(
        status="partial",
        blocks=[AnswerBlock(text=market, citations=[demand]), AnswerBlock(text=costs, citations=[break_even])],
        limitations=missing,
    )


def food_brief(route: str | None, question: str, records: list[dict], draft: Draft | None = None) -> Draft | None:
    if route is None or not re.search(r"[\u0621-\u064A]", question):
        return None
    numbers = {record["id"]: index for index, record in enumerate(records, 1)}
    if route == "branch":
        required = ("food-location-demand", "food-break-even")
        if not all(key in numbers for key in required):
            return None
        if draft and draft.status != "insufficient":
            cited = {number for block in draft.blocks for number in block.citations}
            if {numbers[key] for key in required} <= cited:
                return None
        return Draft(
            status="partial",
            blocks=[
                AnswerBlock(
                    text="لو عندك أكتر من فرع، ابدأ بمبيعات الفروع اللي عندك وعناوين التوصيل. دور على منطقة قريبة من طلب موجود ولسه وصولك ليها ضعيف. قارن الأماكن المرشحة بأسعار المنافسين، ووقت التوصيل، والإيجار، وبعد كده اعمل تجربة بيع تقيس الطلبات المدفوعة.",
                    citations=[numbers["food-location-demand"]],
                ),
                AnswerBlock(
                    text="احسب كام طلب لازم تبيع في كل مكان عشان تغطي تكاليفه الثابتة. اقسم مصاريفه الشهرية على متوسط هامش الطلب بعد المكونات والتغليف والعمولة. قارن المطلوب بالمبيعات في التجربة، وخد في الحسبان الطلب اللي هيتنقل من فرع قديم للفرع الجديد.",
                    citations=[numbers["food-break-even"]],
                ),
            ],
            limitations="ابعت أسماء المناطق اللي بتفكر فيها، ومبيعات فروعك وطلبات التوصيل حسب المنطقة. ساعتها نقدر نقارن الأماكن بالأرقام.",
        )
    required = ("food-menu-margin", "food-break-even", "food-standard-cost")
    if not all(key in numbers for key in required):
        return None
    if draft and draft.blocks:
        return None
    blocks = [
        AnswerBlock(
            text="احسب هامش كل وحدة من صافي سعر البيع بعد تكلفة المكونات والهالك والتغليف والعمولات المتغيرة. استخدم الكمية الصالحة للبيع في حساب تكلفة الوحدة.",
            citations=[numbers["food-menu-margin"], numbers["food-standard-cost"]],
        ),
        AnswerBlock(
            text="اقسم مصاريفك الثابتة في الشهر، زي الإيجار والمرتبات الثابتة، على متوسط هامش الطلب لو هو موجب. ده عدد الطلبات المطلوب عشان تغطي التشغيل. قارن الرقم بعدد الطلبات في تجربة بيع من المكان، وأعد الحساب بسعر توريد أعلى. لو الطلب الفعلي ما بيغطيش التعادل، اختبر تغيير السعر أو التكلفة قبل ما تكبر أو تسيب الفكرة.",
            citations=[numbers["food-break-even"]],
        ),
    ]
    return Draft(
        status="partial", blocks=blocks,
        limitations="محتاج صافي سعر بيع الوحدة، وتكلفتها المتغيرة، ومصاريف الشهر، وعدد الوحدات المتوقع بيعها. بالأرقام دي نقدر نحسب التعادل ونقارن الفكرة ببديل بنفس الطريقة.",
    )


# Only use a budget the user supplied. A pending model question is never a source of amounts.
# Recognize an opening action, independently of the name of the business.
# Require a separately checked cash budget and refuse other common senses of "open".
OPENING_ACTION = re.compile(
    r"\b(?:و?(?:ه?افتح|هفتح|افتتاح|فتح|فاتح|ابدا|هابدا|هبدا|ه?اسس|ه?اطلق)|"
    r"و?ه?اعمل(?=\s+(?:مشروع|نشاط|شغل|محل|مطعم|كافيه|متجر|مخبز|كشك)\b)|"
    r"open(?:ing)?|start(?:ing)?|launch(?:ing)?|set(?:ting)? up)\s+(?=[^\W\d_])", re.I,
)
OTHER_OPENING = re.compile(
    r"\b(?:حساب\w*|وديعه|شهاده|بطاقه|قرض|ملف|تطبيق البنك|صفحه|لينك|رابط|باب|ازاي استخدم|توفير|"
    r"account|deposit|card|mortgage|loan|file|link|page|door|saving|investing|trading|course|job|paying|repaying|spending)\b"
    r"|\b(?:مش|لن|لم|لا|not|never|don't|won't)\s+(?:ه?افتح|هفتح|ابدا|open|start|launch)\b", re.I,
)


def opening_intent(text):
    return bool(OPENING_ACTION.search(text) and not OTHER_OPENING.search(text))


BUDGET = re.compile(r"\b(?:و?معايا|و?عندي|و?ب?ميزاني(?:ه|تي)|و?ب?راس ?(?:ال)?مال(?:ي)?|budget|capital|i have)\b", re.I)
BUDGET_REPLY = re.compile(
    r"(?:(?:ايو[ها]?|اه|نعم|لا|قصدي|yes|no|actually)[ ،,]*)?"
    r"(?:(?:راس ?(?:ال)?مال(?:ي)?|ميزانيتي|الميزانيه|معايا|(?:my )?(?:budget|capital))"
    r"(?: المتاح| المتاح لي| هو| is)?[ :=]*)?(?:[\d.,]+|الف|الفين|مليون)"
    r"(?:\s*(?:الف|الاف|مليون|جنيه|دولار|ريال|درهم|يورو|egp|usd|فقط|بس))*[ .!؟?]*", re.I,
)
PREMISES_AR = "هل المكان والتجهيزات الأساسية متوفرين عندك بالفعل؟"
PREMISES_EN = "Do you already have the premises and essential equipment?"
READY_AR = "تقدر تبدأ في مكان مجهز من غير ما تدفع من رأس المال؟"
READY_EN = "Can you start in an equipped space without spending any of the budget?"
ORDER_AR = "هتدفع كام قبل أول تحصيل للتشغيل أو لأول طلبية من المورد شاملة النقل؟"
ORDER_EN = "How much must you pay for operations or your first order including delivery before receipts start?"
SETUP_AR = "مقدم المكان والتجهيزات الأساسية هيكلفوك كام مع بعض؟"
SETUP_EN = "How much will the premises and basic equipment cost upfront?"
BUDGET_CONFIRMATION = re.compile(r"(?:ايوه|ايوا|اه|نعم|yes|yeah|correct)[ .!؟?]*", re.I)


def shop_budget(question, history, pending):
    """Recognize a first opening budget or the user's reply to an earlier budget prompt."""
    current = normalize_amounts(question).strip()
    parent = question
    confirmation = bool(BUDGET_CONFIRMATION.fullmatch(current))
    premises = None
    if pending in (PREMISES_AR, PREMISES_EN, READY_AR, READY_EN):
        if confirmation or re.fullmatch(r"(?:متوفرين|موجودين|عندي المكان والتجهيزات|yes i do)[ .!]*", current, re.I):
            premises = True
        elif re.fullmatch(r"(?:لا|لسه|مش متوفرين|مش موجودين|no|not yet)[ .!]*", current, re.I):
            premises = False
    if premises is not None:
        if not history:
            return None
        parent = history[-1]
    elif confirmation or BUDGET_REPLY.fullmatch(current):
        if not history or not (BUDGET.search(current) or BUDGET.search(normalize(pending))):
            return None
        parent = history[-1]
        if (len(history) > 1 and BUDGET_REPLY.fullmatch(normalize(parent).strip())
                and not opening_intent(normalize(parent))):
            if confirmation:
                current = normalize(parent)
                confirmation = False
            parent = history[-2]
    elif not BUDGET.search(current) or re.search(r"\b(?:سيرش|ابحث|دور علي|search|browse)\b", current, re.I):
        return None
    original = normalize_amounts(parent)
    if not opening_intent(original) or re.search(
        r"شهري|ايجار|راتب|تسعير|قرض|ضريب|ترخيص|دراسه|ابحث|تحسب|احسب|monthly|\brent\b|license|loan|search|calculate",
        original, re.I,
    ):
        return None
    original_amounts = collect_amounts(parent, [])
    if len(original_amounts) > 1 or (original_amounts and not BUDGET.search(original)):
        return None
    amounts = original_amounts if confirmation or premises is not None else collect_amounts(current, [])
    if len(amounts) != 1:
        return None
    amount = amounts[0][1]
    if amount.percent or amount.time_unit or amount.cadence or amount.value < 0:
        return None
    unit = amount.currency or (original_amounts[0][1].currency if original_amounts else "")
    if not unit:
        return None
    arabic = bool(re.search(r"[ء-ي]", parent))
    budget = f"{fmt(amount.value)} {currency_name(unit, arabic)}"
    # Store only one current value when the user corrects the budget.
    if original_amounts:
        old = original_amounts[0][1]
        if old.percent or old.time_unit or old.cadence:
            return None
        if old.literal not in original:
            return None
        subject = parent if (old.value, old.currency) == (amount.value, unit) else original.replace(old.literal, budget, 1)
        if pending in (PREMISES_AR, PREMISES_EN) and premises is None:
            premises = "budget_confirmed"
    else:
        subject = f"{parent} ({budget})"
    return (subject, budget, arabic, premises) if len(subject) <= 900 else None


def opening_budget_brief(subject, budget, arabic, premises, library):
    keys = ["retail-lease-outlay"]
    if "retail-test-paid-demand" in library.by_id:
        keys.append("retail-test-paid-demand")
    elif "food-location-demand" in library.by_id and has_phrase(searchable(subject), FOOD):
        keys.append("food-location-demand")
    records = [library.by_id[key] for key in keys if key in library.by_id]
    if len(records) != len(keys):
        return None
    if arabic:
        costs = (f"رأس مالك المتاح {budget}. عشان تعرف يكفي ولا لأ، اجمع مقدم المكان والتجهيزات "
                 "وأي خامات أو بضاعة ومصاريف التشغيل لحد أول تحصيل. احسب بس البنود اللي تنطبق عليك واطرح الإجمالي من رأس المال. "
                 "لو الناتج سالب، ده المبلغ الناقص قبل الافتتاح.")
        demand = "قبل ما تلتزم بمصاريف ثابتة، جرّب عرض صغير وسجّل كام شخص دفع فعلاً مقابل المنتج أو الخدمة."
        ask = PREMISES_AR
    else:
        costs = (f"Your available budget is {budget}. Subtract the upfront lease payments, equipment, first "
                 "materials or stock if needed and operating costs until receipts start. A negative result is the funding gap.")
        demand = "Before committing to fixed costs, test a small offer and count customers who actually pay."
        ask = PREMISES_EN
    if premises == "budget_confirmed":
        costs = (f"ثبّتنا رأس المال عند {budget}. لو هتدفع منه للمكان والتجهيزات، احجز تكلفتهم الأول. "
                 "اللي يتبقى هو الحد الأقصى للبضاعة والنقل والتشغيل مع بعض."
                 if arabic else f"Budget confirmed at {budget}. Reserve upfront setup costs first. "
                 "Only the remainder is available for stock, delivery and operations.")
        ask = READY_AR if arabic else READY_EN
    elif premises is True:
        costs = (f"بما إن المكان والتجهيزات متوفرين، ابدأ من الـ{budget} واطرح تكلفة أي خامات أو بضاعة "
                 "ومصاريف التشغيل لحد أول تحصيل. احسب بس اللي لسه هتدفعه."
                 if arabic else f"With the premises and equipment in place, subtract any supplies "
                 f"and operating expenses until the first receipts from {budget}. Count only unpaid costs.")
        ask = ORDER_AR if arabic else ORDER_EN
    elif premises is False:
        ask = SETUP_AR if arabic else SETUP_EN
    texts = [costs, demand][:len(records)]
    if premises is not None:
        texts, records = texts[:1], records[:1]
    blocks = [AnswerBlock(text=text, citations=[n]) for n, text in enumerate(texts, 1)]
    return Draft(status="partial", blocks=blocks, limitations=ask), records


def opening_balance(question, history, pending):
    """An amount supplied for the requested expense is a cost, not a revised budget."""
    if pending not in (ORDER_AR, ORDER_EN, SETUP_AR, SETUP_EN) or not history:
        return None
    current = normalize_amounts(question).strip()
    if not BUDGET_REPLY.fullmatch(current) or BUDGET.search(current) or not opening_intent(normalize(history[-1])):
        return None
    original, costs = collect_amounts(history[-1], []), collect_amounts(current, [])
    if len(original) != 1 or len(costs) != 1:
        return None
    capital, cost = original[0][1], costs[0][1]
    if not capital.currency or cost.currency and cost.currency != capital.currency:
        return None
    arabic = pending in (ORDER_AR, SETUP_AR)
    balance = capital.value - cost.value
    currency = currency_name(capital.currency, arabic)
    equation = f"{fmt(capital.value)} − {fmt(cost.value)} = {fmt(balance)} {currency}."
    if balance < 0:
        return equation + (" التكلفة دي لوحدها أكبر من رأس المال." if arabic else " This cost alone exceeds your budget.")
    if pending in (ORDER_AR, ORDER_EN):
        return equation + (" ده المتبقي للتشغيل قبل أول تحصيل." if arabic else " This is left for operations before the first receipts.")
    return equation + (" ده المتبقي للبضاعة والنقل والتشغيل." if arabic else " This is left for stock, delivery and operations.")
