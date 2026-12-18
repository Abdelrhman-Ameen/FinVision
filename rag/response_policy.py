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


def annotate(data, services, request_id, question=""):
    route = data["route"]
    sources = {s["number"]: s for s in data.get("sources", [])}
    kinds = []
    for i, b in enumerate(data["blocks"]):
        cited = [sources[n] for n in b["citations"] if n in sources]
        if route == "advisory_boundary":
            kind = route
        elif not cited and i == 0 and route in {"calculation", "calculation_and_retrieval", "cash_plan"}:
            kind = "verified_calculation" if data.get("calculation", {}).get("formula") else "calculation"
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
            route in {"definition", "opening_budget"}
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
