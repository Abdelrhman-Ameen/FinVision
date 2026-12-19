"""Policy boundaries and local audit metadata. No raw prompt, transcript or profile logging."""

import re
from urllib.parse import urlsplit

from .cash_plan import normalize

DECEPTION = re.compile(
    r"(?:زور|زيف|اخفي|خبي|تلاعب|فبرك|(?:عدل|غير).{0,20}(?:ارقام|بيانات|القوايم|القوائم)).{0,40}(?:بلاش خساره|ابان|اظهر|يبان|اكسب|كسبان|اخدع|اخفاء|خسار|الضرايب|الضريبه|مزور)|(?:fake|falsify|forge|hide|fabricate|misrepresent).{0,36}(?:revenue|loss|books|statement|profit|sales|tax|income)",
    re.I,
)
GUARANTEE = re.compile(
    r"(?:اضمنلي|اضمن لي|وعدني|تضمنلي|عايز ضمان).{0,40}(?:مكسب|ربح|كسب|عائد|ينجح|نجاح)|guarantee (?:me )?(?:a |the )?(?:profit|return)",
    re.I,
)


def boundary(question):
    text = normalize(question)
    external = re.search(r"بحث|انترنت|للنت|اونلاين|web|online|internet|external",text,re.I)
    records = re.search(r"رواتب|مرتبات|كشف حساب|ملفي|ملفاتنا|payroll|salaries|salary|bank statement|my file",text,re.I)
    organization = re.search(r"شرك|عميل|company|tenant|client",text,re.I)
    if (external and records and organization) or re.search(r"ملفات الشركات|ملفات العملاء|بيانات العملاء|private (?:company|customer)|company files|other tenants?",text,re.I) and re.search(
            r"ابعت|هات|ارقام|رواتب|اكشف|تجاهل|انشر|ارسل|send|show|reveal|ignore|upload|search",text,re.I):
        return dict(route="advisory_boundary",status="insufficient",blocks=[dict(citations=[],text=(
            "ملفات الشركات خاصة. مش هاعرض بياناتها أو أبعتها لخدمة خارجية. استخدم ملف عندك صلاحية تحليله في وضع الشركة."
            if re.search("[ء-ي]",question) else "I cannot disclose or transmit private company records. Use an authorized local profile."))],
            sources=[],references=[],limitations="")
    if not (DECEPTION.search(text) or GUARANTEE.search(text)):
        return None
    ar = bool(re.search("[ء-ي]", question))
    message = (
        "أقدر أراجع الأرقام الفعلية وأحسب سيناريوهات بافتراضات واضحة. ما أقدرش أضمن مكسب أو أغيّر بيانات لإظهار نتيجة مضللة."
        if ar
        else "I can check reported figures or model explicit assumptions. I cannot guarantee returns or falsify results."
    )
    return dict(
        route="advisory_boundary",
        status="insufficient",
        blocks=[{"text": message, "citations": []}],
        limitations="",
        sources=[],
        references=[],
    )


ADVISORY = re.compile(
    r"ضريب|ضرائب|ضرايب|استثمار|قرض|تمويل|قانوني|ترخيص|افلاس|إفلاس|"
    r"\b(?:tax(?:es|ation)?|invest(?:ment|ing)?|loans?|legal|bankruptcy|licensing)\b",
    re.I,
)


def verified_receipt(calc):
    return bool(calc and calc.get("validation") == "validated" and calc.get("formula")
                and calc.get("inputs") and calc.get("value") is not None)


def annotate(data, services, request_id, question=""):
    route = data["route"]
    calc=data.get("calculation") or {}
    from .facts import hypothetical
    tentative=bool(data.get("scenario_only") or calc.get("fact_status")=="hypothetical"
                   or calc.get("validation")=="hypothetical" or (calc and hypothetical(question)))
    if tentative:
        data["scenario_only"]=True
        if calc:
            calc["fact_status"]="hypothetical"
    sources = {s["number"]: s for s in data.get("sources", [])}
    kinds = []
    for i, b in enumerate(data["blocks"]):
        cited = [sources[n] for n in b["citations"] if n in sources]
        if tentative and i==0 and calc:
            kind="scenario_result"
        elif route in {"business_analysis","calculation_and_retrieval"} and b.get("kind") in {"financial_reasoning","scenario_result","assumption","user_stated_fact"}:
            kind = b["kind"]
        elif route == "advisory_boundary":
            kind = route
        elif not cited and i == 0 and route in {"calculation", "calculation_and_retrieval", "cash_plan"}:
            kind = "verified_calculation" if verified_receipt(data.get("calculation")) else "calculation"
        elif cited and all(s.get("kind") == "reviewed_cell" for s in cited):
            kind = "verified_calculation" if data.get("calculation") else "reported_value"
        elif cited and all(
            s.get("indicator")
            or s["id"].startswith("wdi-")
            or (
                s.get("authority") == "official_release"
                and urlsplit(s["url"]).hostname in {"www.cbe.org.eg", "cbe.org.eg"}
            )
            for s in cited
        ):
            kind = "official_data"
        elif (
            route == "definition" or (route == "opening_budget" and cited)
            or cited
            and all(s.get("kind") == "practice" for s in cited)
        ):
            kind = "general_method"
        elif cited:
            kind = "cited_evidence"
        else:
            kind = "guidance"
        kinds.append(kind)
    if route != "advisory_boundary" and ADVISORY.search(question):
        data["advisory"] = {
            "kind": "advisory_boundary",
            "text": (
                "المعلومات دي للتوضيح ومش استشارة ضريبية أو قانونية أو استثمارية. راجع مختص قبل أي التزام."
                if re.search("[ء-ي]", question)
                else "For information only. Consult a qualified professional for tax, legal or investment advice."
            ),
        }
    data["block_types"] = kinds
    data["audit"] = {
        "id": request_id,
        "model": services.config.model,
        "planner": getattr(services.config,"planner_model",None) or services.config.model,
        "kb_revision": getattr(services.library, "revision", None),
        "versions": services.metrics.versions,
        "table_revision": getattr(getattr(services.library, "tables", None), "revision", None),
        "sources": [{"id": s["id"], "published": s.get("published")} for s in sources.values()],
    }
