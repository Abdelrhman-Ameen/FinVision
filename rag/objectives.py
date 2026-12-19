"""Join independent public releases with a local calculation. Only catalog queries leave the process."""

import asyncio
from decimal import Decimal
import re

from .cash_plan import fmt
from .chat_answers import citation
from .facts import canonical, extract_facts
from .indicators import named_countries
from .web_search import (
    CURRENT_PUBLIC_CONTEXT,
    PUBLIC_CONTEXT_TOPICS,
    WebSearchUnavailable,
    current_cpi,
    imf_projection,
    imf_projection_plan,
    official_policy_decision,
    search_web,
)

RATE = re.compile(r"(-?\d+(?:\.\d+)?)\s*[%٪]")
COMPARE = re.compile(r"قارن|اعلي|اقل|اكبر|اصغر|مقارن|فرق|higher|lower|compar|exceed|beat", re.I)
ANNUAL = re.compile(r"سنوي|في السنه|لمده سنه\b|annual|yearly|one year", re.I)
RETURN = re.compile(r"عائد|فايد|فائد|interest|yield|return", re.I)
LABELS = {
    "policy": ("سعر الإقراض", "overnight lending rate"),
    "cpi": ("التضخم", "inflation"),
    "fx": ("سعر الصرف", "exchange rate"),
    "return": ("العائد السنوي", "annual return"),
    "compare": ("المقارنة", "comparison"),
    "calculation": ("الحساب المطلوب", "calculation"),
    "advice": ("التوجيه", "guidance"),
    "imf": ("توقعات صندوق النقد", "IMF projection"),
}
TOPICS = dict(zip(("policy", "cpi", "fx"), PUBLIC_CONTEXT_TOPICS, strict=True))


async def release(deps, topic, ar):
    if deps.config.web_search == "off" or topic == "fx":
        return None
    source = TOPICS[topic]
    try:
        records = await search_web(
            deps.web_client, deps.config.web_search, source.query, key=deps.config.ollama_search_key
        )
    except (WebSearchUnavailable, TimeoutError):
        return None
    records = source.official_sources(records)
    notice = (
        official_policy_decision(records, ar)
        if source.policy_release
        else current_cpi(records, source.question, ar)
    )
    if notice and (rate := RATE.search(notice[0])):
        return notice[0], notice[1], Decimal(rate[1])
    return None


def annual_return(text, facts):
    money = [f for f in facts if f.role == "money" and f.currency and f.unit_basis == "total"]
    rates = [f for f in facts if f.role == "ratio" and f.unit_basis == "rate"]
    terms = [f for f in facts if f.role == "duration"]
    if (
        len(money) + len(rates) + len(terms) != len(facts)
        or len(terms) > 1
        or len(money) != 1
        or len(rates) != 1
        or not ANNUAL.search(text)
        or not RETURN.search(text)
        or re.search(r"شهري|يومي|مركب|monthly|daily|compound", text)
    ):
        return None
    amount, rate = money[0], rates[0]
    term = terms[0] if terms else None
    divisor = {"month": 12, "year": 1}.get(term.unit_basis if term else "year")
    if not divisor or (term and not 0 < term.value <= divisor):
        return None
    months = term.value if term else Decimal(1)
    factor = f" × {fmt(months)} ÷ {divisor}" if term else ""
    if (
        amount.period_type not in {"unknown", "year"}
        or rate.period_type not in {"unknown", "year"}
        or not 0 <= rate.value <= 100
        or not 0 < amount.value < Decimal("1e19")
    ):
        return None
    return dict(
        kind="percentage_of",
        validation="validated",
        formula=f"{fmt(amount.value)} × {fmt(rate.value)}%" + factor,
        inputs={
            "amount": str(amount.value),
            "rate": str(rate.value),
            **({"duration": str(months)} if term else {}),
        },
        unit=amount.currency,
        spans={
            "amount": amount.span_id,
            "rate": rate.span_id,
            **({"duration": term.span_id} if term else {}),
        },
        currency=amount.currency,
        value=str(amount.value * rate.value * months / (100 * divisor)),
        assumptions=["simple annual gross return"],
    )


def projections(text):
    # Split public goals before interpreting country, date and unit. No raw clause goes on the wire.
    parts = re.split(r"[؟?؛;،,]|\s+and\s+|\s+و(?=(?:توقع|ايه|ما |كم |هل ))", text)
    asks = [part for part in parts if re.search(r"صندوق النقد|imf|weo", part, re.I)]
    specs = []
    for part in asks:
        part = re.sub(r"معدل النمو الحقيقي|real economic growth", "real GDP growth", part, flags=re.I)
        candidates = imf_projection_plan(part)
        if not candidates:
            return []
        specs.extend(candidates)
    return list(dict.fromkeys(specs))[:4] if asks and len(specs) <= 4 else ([] if asks else None)


async def split_request(question, deps, market):
    """Join independently answerable clauses without exporting private operands."""
    from .business import analyze, numeric_request, problem
    from .financial_program import InvalidProgram
    from .relations import local_plan
    from .ledger import Ledger
    from .evidence_guard import METHOD_REQUEST, select_method
    from .indicators import indicator_match, known_metrics
    from .chat_answers import observation_answer, reply
    from starlette.concurrency import run_in_threadpool

    parts = [
        p.strip()
        for p in re.split(
            r"[؟?؛;]\s*|\s+and (?=how |what |why )|\s+و(?=ازاي|إزاي|كيف|ما هو|ايه اخر)", question, flags=re.I
        )
        if p.strip()
    ]
    if not 2 <= len(parts) <= 4 or not hasattr(deps, "planner"):
        return None
    local = [
        p
        for p in parts
        if numeric_request(p + "?")
        and len(extract_facts(p)) >= 3
        and not any(re.search(v.signal, canonical(p), re.I) for v in TOPICS.values())
    ]
    if len(local) != 1:
        return None
    others = [p for p in parts if p != local[0]]

    def classify(p):
        if known_metrics(p) and re.search(r"\b(?:19|20)\d\d\b", canonical(p)):
            return "observation"
        if CURRENT_PUBLIC_CONTEXT.search(canonical(p)) and any(
            re.search(v.signal, canonical(p), re.I) for v in TOPICS.values()
        ):
            return "official"
        if METHOD_REQUEST.search(p):
            return "method"
        return "unknown"

    if any(classify(p) == "unknown" for p in others):
        return None
    ar = bool(re.search("[ء-ي]", question))
    q = local[0] + ("؟" if ar else "?")
    facts = extract_facts(q)
    try:
        result = await analyze(deps.planner, q, local_plan(q, facts), facts, Ledger(), deps.library, market)
        base = result.get("answer") or problem("missing_inputs", ar)
    except InvalidProgram as exc:
        base = problem(str(exc), ar)
    base["route"] = "calculation_and_retrieval"
    base.pop("clarify_span", None)
    goals = [dict(kind="calculation", status="answered" if base["status"] == "answered" else "unresolved")]
    missing = [base["limitations"]] if base["limitations"] else []
    for p in others:
        kind = classify(p)
        draft = None
        if kind == "official":
            for name, topic in TOPICS.items():
                if not re.search(topic.signal, canonical(p), re.I):
                    continue
                notice = (
                    await release(deps, name, ar)
                    if market == "EGY" and not set(named_countries(p)) - {"EGY"}
                    else None
                )
                if notice:
                    index = max((s["number"] for s in base["sources"]), default=0) + 1
                    base["sources"].append(citation(index, dict(notice[1], authority="official_release")))
                    base["blocks"].append(dict(text=notice[0], citations=[index]))
                else:
                    missing.append(LABELS[name][int(not ar)])
                goals.append(dict(kind=name, status="answered" if notice else "unresolved"))
            continue
        if kind == "observation":
            country = next(iter(named_countries(p)), market)
            match = await run_in_threadpool(indicator_match, deps.library.database, p, country)
            if match and match.records and not match.message:
                draft, records = observation_answer(match.records, [], ar), match.records
        elif kind == "method":
            selected = await select_method(deps.planner, deps.library, p, "general", market, ar)
            if selected:
                draft, records = selected
        if draft and draft.blocks:
            extra = reply(draft, records, "retrieval")
            offset = max((s["number"] for s in base["sources"]), default=0)
            base["sources"].extend(dict(s, number=offset + s["number"]) for s in extra["sources"])
            base["blocks"].extend(
                dict(b, citations=[i + offset for i in b["citations"]]) for b in extra["blocks"]
            )
        ok = bool(draft and draft.blocks and draft.status == "answered")
        goals.append(dict(kind=kind, status="answered" if ok else "unresolved"))
        if not ok:
            missing.append(("الطريقة" if kind == "method" else "المؤشر") if ar else kind)
    base["goals"] = goals
    if any(g["status"] != "answered" for g in goals):
        base.update(
            status="partial" if base["blocks"] else "insufficient",
            limitations=(("لم يكتمل التحقق من " if ar else "Unresolved: ") + ", ".join(missing))[:500],
        )
    return base


async def compound(question, deps, market):
    if result := await split_request(question, deps, market):
        return result
    text = canonical(question)
    topics = [k for k, v in TOPICS.items() if re.search(v.signal, text, re.I)]
    if not topics or market != "EGY" or not CURRENT_PUBLIC_CONTEXT.search(text):
        return None
    facts = extract_facts(question)
    mixed = len(facts) >= 2 and any(f.role == "ratio" for f in facts)
    forecasts = projections(text)
    if (len(topics) < 2 and not mixed and forecasts is None) or set(named_countries(question)) - {"EGY"}:
        return None
    if forecasts is None and any(
        f.value >= 1900 and f.value <= 2099 and not f.currency and f.role == "money" for f in facts
    ):
        return None
    ar = bool(re.search("[ء-ي]", text))
    blocks, sources, achieved = [], [], set()
    goals = topics.copy()
    calc = annual_return(text, facts) if mixed else None
    rates = {}
    if mixed:
        goals.insert(0, "return" if RETURN.search(text) else "calculation")
    if calc:
        rates["return"] = Decimal(calc["inputs"]["rate"])
        label = "العائد البسيط للفترة قبل أي خصومات" if ar else "Simple gross return for the period"
        blocks.append(
            dict(
                text=f"{label}  {calc['formula']} = {fmt(Decimal(calc['value']))} {calc['unit']}.",
                citations=[],
            )
        )
        achieved.add("return")
    tasks = [release(deps, k, ar) for k in topics]
    if forecasts and deps.config.web_search != "off":
        tasks.extend(imf_projection(deps.web_client, *spec, arabic=ar) for spec in forecasts)
    releases = await asyncio.gather(*tasks)
    for kind, notice in zip(topics, releases):
        if notice:
            sentence, record, rates[kind] = notice
            sources.append(citation(len(sources) + 1, dict(record, authority="official_release")))
            blocks.append(dict(text=sentence, citations=[len(sources)]))
            achieved.add(kind)
    if COMPARE.search(text):
        goals.append("compare")
        if len(rates) == 2 and len(goals) == 3 and "cpi" in rates:
            other = next(k for k in rates if k != "cpi")
            delta = rates[other] - rates["cpi"]
            label = LABELS[other][int(not ar)]
            message = (
                f"الفرق بين {label} والتضخم المنشور = {fmt(delta)} نقطة مئوية. دي مقارنة مع قراءة سابقة، مش توقع للتضخم."
                if ar
                else f"The {label} minus reported inflation is {fmt(delta)} percentage points. This is not an inflation forecast."
            )
            blocks.append(dict(text=message, citations=list(range(1, len(sources) + 1))))
            achieved.add("compare")
    if forecasts is not None:
        goals.append("imf")
        readings = releases[len(topics) :]
        for item in filter(None, readings):
            sentence, record = item
            sources.append(citation(len(sources) + 1, record))
            blocks.append(dict(text=sentence, citations=[len(sources)]))
        if readings and all(readings):
            achieved.add("imf")
    if re.search(r"نصيح|مخاطر|خطر|تنصح|risk|advice|recommend", text):
        goals.append("advice")
        from .business import compose

        if getattr(deps, "planner", None) and getattr(deps, "library", None):
            guide = await compose(deps.planner, question, None, deps.library, market)
            if guide["blocks"]:
                blocks.extend(guide["blocks"])
                achieved.add("advice")
    missing = [LABELS[k][int(not ar)] for k in goals if k not in achieved]
    note = ("لسه محتاج أتحقق من " if ar else "Still unverified: ") + ", ".join(missing)
    return dict(
        route="calculation_and_retrieval" if calc else "web_search",
        status=("partial" if blocks else "insufficient") if missing else "answered",
        limitations=note if missing else "",
        blocks=blocks,
        sources=sources,
        references=[],
        goals=[dict(kind=k, status="answered" if k in achieved else "unresolved") for k in goals],
        **({"calculation": calc} if calc else {}),
    )
