"""Cited definitions for fully matched glossary requests in either language."""

import re

from .chat_answers import reply
from .data_tools.rag_library import ARABIC, card_record
from .generation import AnswerBlock, Draft

GUIDE = "https://www.sec.gov/about/reports-publications/beginners-guide-financial-statements"
# One short paraphrase per term. Definitions only apply to unqualified introductory requests.
DEFINITIONS = {
    "revenue": (
        "revenue|revenues|sales|ايراد|ايرادات|مبيعات",
        "الإيراد هو قيمة المبيعات أو الخدمات اللي حققها النشاط خلال الفترة قبل طرح المصروفات. توقيت التحصيل ممكن يختلف.",
        "Revenue is the amount earned from sales or services over a period before expenses. Collection may happen later.",
    ),
    "gross-profit": (
        "gross profit|مجمل الربح|اجمالي الربح",
        "مجمل الربح هو صافي المبيعات بعد خصم تكلفة اللي اتباع، قبل باقي مصاريف التشغيل.",
        "Gross profit is net sales less the cost of sales, before other operating expenses.",
    ),
    "net-income": (
        "net profit|net income|net earnings|صافي الربح|صافي الارباح|صافي الدخل",
        "صافي الربح هو نتيجة الفترة بعد حساب الإيرادات وباقي الدخل وخصم التكاليف والمصروفات والضرائب. النتيجة السالبة خسارة.",
        "Net income is the result after including revenues and other income and deducting costs, expenses and taxes. A negative result is a loss.",
    ),
    "cash-flow": (
        "cash flow|cash flows|تدفق النقدي|تدفقات النقديه|تدفق نقدي",
        "التدفق النقدي بيتتبع الفلوس اللي دخلت وخرجت فعلًا خلال الفترة من التشغيل والاستثمار والتمويل.",
        "Cash flow tracks cash received and paid over a period through operating, investing and financing activities.",
    ),
    "assets": (
        "assets|اصول|موجودات",
        "الأصول موارد ليها قيمة للشركة، زي النقدية والمخزون والمعدات.",
        "Assets are resources of value to the company, including cash, inventory and equipment.",
    ),
    "liabilities": (
        "liabilities|التزامات|خصوم",
        "الالتزامات هي اللي على الشركة للغير، زي مستحقات الموردين والقروض.",
        "Liabilities are obligations owed to others, including supplier balances and loans.",
    ),
    "equity": (
        "equity|حقوق الملكيه|حقوق المساهمين",
        "حقوق الملكية هي قيمة الأصول ناقص الالتزامات في تاريخ الميزانية.",
        "Equity is the value of assets less liabilities on the balance sheet date.",
    ),
}
ALIASES = {name: key for key, (names, _, _) in DEFINITIONS.items() for name in names.split("|")}
ALIASES.update(
    {
        "هامش المساهمه": "retail-unit-contribution",
        "unit contribution margin": "retail-unit-contribution",
        "نقطه التعادل": "food-break-even",
        "break-even point": "food-break-even",
    }
)


def glossary(question, library, arabic):
    query = " ".join(question.translate(ARABIC).casefold().strip(" ?؟.").split())
    match = re.fullmatch(
        r"(?:(?:ايه |ما هو |ما هي )?الفرق بين|قارن بين|يعني ايه|ما هو|ما هي|تعريف|اشرح(?: لي)?|"
        r"what is the difference between|difference between|what (?:is|are)|define|explain|compare) (.+)",
        query,
    )
    if not match:
        return None
    parts = re.split(r" (?:and |vs\.? |with |و ?)", match[1])
    if len(parts) != 1 + int(bool(re.search(r"الفرق بين|قارن بين|difference between|compare", query))):
        return None
    records, blocks = [], []
    for part in parts:
        key = ALIASES.get(part) or ALIASES.get(part.removeprefix("ال").removeprefix("the "))
        if not key:
            return None
        if key in DEFINITIONS:
            names, ar, en = DEFINITIONS[key]
            row = card_record(
                dict(
                    id="sec-" + key,
                    kind="definition",
                    title_ar="SEC · " + names.split("|")[0].title(),
                    source=GUIDE,
                    locator="Beginners' Guide to Financial Statements",
                    year=None,
                    regions=["GLOBAL"],
                    tags=names.split("|"),
                    scope="Introductory financial statements",
                    finding_ar=ar,
                    application_ar="",
                    limit_ar="تعريف عام.",
                    text_en=en,
                )
            )
        else:
            row = library.by_id.get(key)
            if not row:
                return None
        records.append(row)
        blocks.append(
            AnswerBlock(
                text=row["finding_ar"] if arabic else row["text"].split("\n")[-2], citations=[len(records)]
            )
        )
    return reply(Draft(status="answered", blocks=blocks, limitations=""), records, "definition")
