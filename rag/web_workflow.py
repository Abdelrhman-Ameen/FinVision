"""Public search policy, bounded retries and citation merging for the chat graph."""

import re
from urllib.parse import urldefrag

from langgraph.runtime import Runtime

from .cash_plan import normalize
from .chat_answers import complete_answer, insufficient
from .chat_state import ChatState, Search, Services
from .evidence_guard import METHOD_REQUEST, guard_draft, publication_reference, review_grounding
from .response_policy import ADVISORY
from .generation import AnswerBlock, Draft, GenerationProblem, planning_step, remaining_calls
from .indicators import EGYPT_CPI_PERIOD
from .web_search import (
    WebSearchUnavailable,
    decide_web,
    event_sources,
    official_policy_decision,
    current_cpi,
    public_research_query,
    search_web,
)


def conceptual_question(question):
    return bool(re.search(
        r"أسباب|اسباب|الفرق بين|causes of|difference between|what causes", question, re.I
    ))


def with_note(answer: dict, note: str):
    limits = " ".join(filter(None, (answer["limitations"], note)))
    return {"answer": {**answer, "limitations": limits}}


def planning_request(state):
    """Offer a local experiment only for operational advice, never a missing fact or result."""
    if (state["turn"].explicit_web or state.get("public_context") or state.get("calculation")
            or state.get("factual_request") or state.get("evidence_request") or state.get("wants_public_research")
            or state.get("facet") in {"tax", "regulation"}):
        return False
    research = state.get("research")
    if research and research.deliverable not in {"method", "decision", "assessment"}:
        return False
    q = state["turn"].question
    text = normalize(q)
    if ADVISORY.search(q) or ADVISORY.search(text) or re.search(
        r"\d|كام|كم |احسب|سعر|اسعار|نسبه|دراسه|دليل|مصدر|تقرير|رسمي|قانون|تضخم|فايده|دولار|"
        r"بحث|سيرش|اخر |بيانات|ارقام|حاليا|اليوم|\bGDP\b|how (?:many|much)|calculat|price|official|"
        r"statistics|survey|research|study|report|source|evidence|\brate\b|inflation|latest|today|search", text, re.I
    ):
        return False
    business = re.search(
        r"مشروع|شغل|نشاط|محل|ورشه|متجر|خدمه|زب[او]|عملا|مورد|بضاعه|مبيع|طلبات|منتج|تسويق|مخزون|"
        r"business|shop|service|store|sales|supplier|customer|demand|product|inventory|marketing", text, re.I,
    )
    advice = METHOD_REQUEST.search(q) or re.search(
        r"عايز|اعمل ايه|بفكر|ناوي|محتار|تنصح|اقترح|ابد[اأ]|مشكله|should i|ideas? for|suggest|advice", text, re.I,
    )
    return bool(business and advice)


async def local_guidance(state, deps):
    if deps.config.provider != "ollama" or not deps.config.semantic_planner or not planning_request(state):
        return None
    arabic = state["arabic"]
    idea = await planning_step(deps.planner, state["turn"].question, arabic)
    if not idea:
        idea = ("جرّب تغيير واحد على نطاق صغير وقارن النتيجة بالوضع الحالي في ظروف متشابهة قبل ما تعمّم التجربة."
                if arabic else "Try one change on a small scale and compare it with the current approach under similar conditions.")
    ask = ("عندك نتيجة من قبل التجربة نقدر نقارن بيها؟" if arabic else
           "What baseline can we compare the trial against?")
    return dict(route="planning", status="partial", blocks=[dict(text=idea, citations=[])],
                sources=[], references=[], limitations=ask)


async def approve_search(state: ChatState, runtime: Runtime[Services]):
    deps = runtime.context
    config = deps.config
    turn = state["turn"]
    question, explicit_web = turn.question, turn.explicit_web
    local = state["candidate"]
    draft, records = local.draft, local.records
    answer = complete_answer(state, draft, records, local.route, local.related)
    public_context = state["public_context"]
    arabic = state["arabic"]
    research = state.get("research")
    wants_public_research = state["wants_public_research"]
    calculation = state["calculation"]
    evidence_request = state["evidence_request"]
    factual_request = state["factual_request"]
    isolated_topic = state["isolated_topic"]
    previous = state["previous"]
    cutoff = state["cutoff"]
    country = state["country"]
    calculation_history = state["calculation_history"]
    raw_question = state["raw_question"]
    if public_context:
        answer["limitations"] = " ".join(filter(None, (answer["limitations"], public_context.guidance)))

    if not answer["blocks"] and local.route == "retrieval" and not answer["limitations"]:
        if advice := await local_guidance(state, deps):
            return {"answer": advice}

    if config.web_search == "off":
        if explicit_web or not answer["blocks"]:
            note = "بحث الويب مقفول في الإعدادات." if arabic else "Web search is disabled in settings."
            return with_note(answer, note)
        return {"answer": answer}
    missing_public_fact = bool(
        draft.status == "partial" and ((research and research.deliverable == "fact") or wants_public_research)
    )
    if (draft.blocks and not (explicit_web or missing_public_fact)) or (
        calculation is not None and not (evidence_request or public_context)
    ):
        return {"answer": answer}
    resolved_request = research.request if research and research.deliverable == "fact" else ""
    public_method = bool(research and research.deliverable == "method")
    public_assessment = bool(research and research.deliverable == "assessment")
    lookup_question = (
        public_context.question if public_context else factual_request or evidence_request or question
    )
    verified_query = ""
    if wants_public_research:
        verified_query = isolated_topic or (public_research_query(research.search_terms) if research else "")
    elif calculation and evidence_request:
        verified_query = public_research_query(evidence_request)
    if evidence_request and calculation and not (public_context or verified_query):
        return with_note(
            answer,
            "محتاج موضوع عام ومحدد عشان أبحث عنه."
            if arabic
            else "I need a specific public topic to search for.",
        )
    answer_history = [] if public_context or evidence_request else previous
    search_history = answer_history
    if cutoff and records:
        lookup_question = (
            f"إيه آخر قراءة رسمية منشورة للتضخم العام السنوي في مصر في المدن حتى {cutoff.isoformat()}؟ اذكر شهر الرصد."
            if arabic
            else f"What was Egypt's latest published official urban headline year-over-year inflation as of {cutoff.isoformat()}? State the observation month."
        )
        verified_query = (
            f"Central Bank of Egypt official headline CPI inflation latest release "
            f"as of {cutoff.isoformat()} {EGYPT_CPI_PERIOD:%B %Y}"
        )
        search_history = [*previous, question]
    decision = await decide_web(
        deps.planner,
        lookup_question,
        search_history,
        country,
        resolved_request=resolved_request,
        verified_query=verified_query,
        allow_method=public_method or bool(wants_public_research),
        allow_assessment=public_assessment,
        missing_detail=draft.limitations if missing_public_fact else "",
        privacy_context=() if evidence_request else [*calculation_history, raw_question],
        event_reference=turn.event_reference,
        explicit=explicit_web,
        public_context=public_context,
    )
    if decision is None:
        if answer["blocks"] or answer["limitations"]:
            return {"answer": answer}
        return with_note(
            answer,
            "ممكن تحدد اسم النشاط أو الجهة أو الفترة اللي عايز تتحقق منها؟"
            if arabic
            else "Which business activity, organization, or time period should I check?",
        )
    if decision.action == "private":
        if answer["blocks"] or answer["limitations"]:
            return {"answer": answer}
        return with_note(
            answer,
            "عشان أجاوب على حاجة تخص نشاطك، ابعت التفاصيل اللي تحب نحللها هنا."
            if arabic
            else "To answer a question about your business, share the details you want to analyze here.",
        )
    if decision.action == "clarify":
        if draft.blocks:
            return {"answer": answer}
        return {"answer": complete_answer(state, insufficient(decision.followup), [], "clarification")}
    if decision.action != "search_public" or not decision.query:
        return {"answer": answer}
    mode = "look_up"
    if not public_context:
        if factual_request:
            mode = "source_brief"
        elif evidence_request:
            mode = "explain"
        elif public_assessment:
            mode = "assessment"
        elif public_method and not conceptual_question(lookup_question):
            mode = "method"
    search = Search(decision.query, lookup_question, answer_history, mode, missing_public_fact)
    return {"search": search, "local_answer": answer}


async def search_public(state: ChatState, runtime: Runtime[Services]):
    deps = runtime.context
    config = deps.config
    search = state["search"]
    alternative = state.get("alternate")
    from .web_search import public_projection, _sensitive
    # Enforce the boundary on every attempt, including retries. A private turn
    # can only request a server-defined topic, never an alternate model query.
    query = alternative or search.query
    restricted = (_sensitive(state.get("raw_question","")) or
                  bool(getattr(state.get("ledger"),"projects",())))
    context = state.get("public_context")
    if restricted and (not context or query != context.query or not public_projection(query)):
        return {"answer": state["local_answer"]}
    if not alternative:
        runtime.stream_writer("web")
    try:
        web_records = await search_web(
            deps.web_client, config.web_search, alternative or search.query, key=config.ollama_search_key
        )
    except WebSearchUnavailable:
        if deps.metrics:
            deps.metrics.counts["search.unavailable"]+=1
        if alternative:
            return {"web_records": [], "retried": True}
        note = "بحث الويب غير متاح دلوقتي." if state["arabic"] else "Web search is temporarily unavailable."
        answer = dict(
            state["local_answer"], web_search={"provider": config.web_search, "status": "unavailable"}
        )
        answer["limitations"] = " ".join(filter(None, (answer["limitations"], note)))
        return {"answer": answer}

    turn = state["turn"]
    public_context = state["public_context"]
    if turn.event_reference:
        web_records = event_sources(web_records, turn.event_reference)
    if public_context:
        web_records = public_context.official_sources(web_records)
    if alternative:
        return {"web_records": web_records, "retried": True}

    local = state["candidate"]
    draft, records = local.draft, local.records
    arabic, cutoff = state["arabic"], state["cutoff"]
    answer = dict(state["local_answer"], web_search={"provider": config.web_search, "status": "not_found"})
    if not draft.blocks and not public_context:
        note = (
            "بحثت على النت. المصادر اللي عندي ما فيهاش دليل مباشر كفاية للإجابة على السؤال ده. "
            "لو معاك اسم تقرير أو جهة معينة ابعته عشان أضيّق البحث."
            if arabic
            else "I searched the web, and the results did not confirm the answer. A report name or publisher would help narrow the search."
        )
        answer["limitations"] = " ".join(filter(None, (answer["limitations"], note)))
    elif draft.blocks:
        note = (
            "بحثت على النت، والنتائج ما أكدتش معلومات إضافية."
            if arabic
            else "I searched the web, and the results did not verify any additional information."
        )
        answer["limitations"] = " ".join(filter(None, (answer["limitations"], note)))
    if not web_records:
        if not public_context and conceptual_question(search.question) and state.get("research"):
            return {"web_records": [], "local_answer": answer}
        if public_context:
            return with_note(
                answer,
                "بحثت عن البيان الرسمي ولسه محتاج مصدر يؤكد القرار وتاريخه."
                if arabic
                else "I searched for the official release and still need a source confirming the decision and date.",
            )
        return {"answer": answer}
    notice = None
    if public_context:
        notice = (official_policy_decision(web_records, arabic) if public_context.policy_release
                  else current_cpi(web_records, state["turn"].question, arabic))
    if notice:
        text, record = notice
        record = dict(record, authority="official_release")
        official = Draft(
            status="partial" if public_context.guidance else "answered",
            blocks=[AnswerBlock(text=text, citations=[1])],
            limitations=public_context.guidance,
        )
        answer = complete_answer(state, official, [record], "web_search")
        answer["web_search"] = {"provider": config.web_search, "status": "answered"}
        return {"answer": answer}
    if public_context and (public_context.policy_release or "headline urban CPI" in public_context.query):
        # Never hand a stale or mismatched official release to the general generator.
        return with_note(answer, "ما قدرتش أتحقق من بيان حديث يطابق المطلوب." if arabic else
                         "I could not verify a recent release matching this measure.")
    if cutoff and records:
        official = urldefrag(records[0]["source"]).url
        match = next((item for item in web_records if urldefrag(item["source"]).url == official), None)
        if match:
            answer = complete_answer(state, draft, [match], "web_search")
            answer["web_search"] = {"provider": config.web_search, "status": "answered"}
            return {"answer": answer}
    return {"web_records": web_records, "local_answer": answer}


def release_excerpt(question, records):
    """Return dated source metadata only. Never turn a page date into an event date."""
    if not re.search(r"publish|release|publication|نشر|صدور|صدر", question, re.I):
        return None
    from .evidence_guard import publication_terms

    matches = []
    requested = publication_terms(question)
    for i, row in enumerate(records, 1):
        stamp = row.get("published") or ""
        title = row["title"]
        if not re.fullmatch(r"\d{4}(?:-\d{2}(?:-\d{2})?)?", stamp):
            continue
        if not (requested & publication_terms(title)):
            continue
        if not re.search(r"(?<!\d)" + re.escape(stamp[:4]) + r"(?!\d)", row["text"]):
            continue
        matches.append(AnswerBlock(text=f"{title} · {stamp}", citations=[i]))
    if len(matches) == 1:
        note = ("ده تاريخ نشر المصدر. راجع عنوان الوثيقة والفترة اللي بتغطيها." if re.search(r"[ء-ي]",question)
                else "This is the source publication date. Check the title and reporting period.")
        return Draft(status="partial", blocks=matches, limitations=note)
    return None


async def verify_web(state: ChatState, runtime: Runtime[Services]):
    deps = runtime.context
    question = state["turn"].question
    search = state["search"]
    mode, lookup_question, answer_history = search.mode, search.question, search.history
    evidence = state["web_records"]
    if not evidence:
        return retry_or_finish(state, insufficient(""), evidence)
    if remaining_calls() is not None and remaining_calls() < 2 and search.missing_fact:
        excerpt = release_excerpt(lookup_question, evidence)
        return retry_or_finish(state, excerpt or insufficient(""), evidence)
    evidence_request = state["evidence_request"]
    public_context = state["public_context"]
    factual_request = state["factual_request"]
    calculation = state["calculation"]
    query = state["query"]
    country = state["country"]
    arabic = state["arabic"]
    web_context = {"evidence_mode": mode}
    if mode == "look_up" and re.search(r"الفرق بين|difference between", lookup_question, re.I):
        web_context["requested_deliverable"] = (
            "Explain the difference in meaning, scope and units using cited definitions or observations. "
            "Use a separate block for each supported concept. Do not subtract unlike indicators. "
            "For conceptual differences describe units as currency vs percent. Omit magnitudes and "
            "examples unless requested. Never infer a formula or mechanism not present in the excerpts."
        )
    if evidence_request and not (public_context or factual_request):
        web_context["evidence_request"] = lookup_question
        if calculation:
            web_context["calculation_already_displayed"] = calculation[0]
    generation_question = (
        question if evidence_request and not (public_context or factual_request) else lookup_question
    )
    try:
        proposed = await deps.generator.respond(
            generation_question, answer_history, evidence, context=web_context
        )
    except GenerationProblem:
        proposed = insufficient("")
    original_count=len(proposed.blocks)
    proposed = guard_draft(proposed, evidence, lookup_question if factual_request else query, country, arabic)
    checked = proposed
    if proposed.blocks:
        checked = await review_grounding(
            deps.planner,
            proposed,
            evidence,
            lookup_question,
            lookup_question,
            answer_history,
            country,
            lookup=mode in {"look_up", "source_brief"},
        )

    if deps.metrics and original_count:
        deps.metrics.counts["verification.web.blocks"]+=original_count
        deps.metrics.counts["verification.web.removed"]+=original_count-len(checked.blocks)
    return retry_or_finish(state, checked, evidence)


def retry_or_finish(state, checked, evidence):
    search = state["search"]
    retry = state["factual_request"] or (
        not evidence and not state["public_context"] and not state["calculation"]
        and not state["turn"].explicit_web and conceptual_question(search.question)
    )
    if not checked.blocks and "alternate" not in state and retry and state.get("research"):
        alternate = public_research_query(state["research"].search_terms)
        if alternate and alternate.casefold() != search.query.casefold():
            return {"web_draft": checked, "alternate": alternate, "original_records": evidence}
    return {"web_draft": checked}


def after_verification(state: ChatState):
    if state.get("alternate") and not state["web_draft"].blocks and not state.get("retried"):
        return "search_public"
    return "finish_web"


async def finish_web(state: ChatState, runtime: Runtime[Services]):
    config = runtime.context.config
    local = state["candidate"]
    draft, records = local.draft, local.records
    missing_public_fact = state["search"].missing_fact
    explicit_web = state["turn"].explicit_web
    web_draft = state["web_draft"]
    web_records = (
        state["web_records"] if web_draft.blocks else state.get("original_records", state["web_records"])
    )
    answer = state["local_answer"]
    factual_request = state["factual_request"]
    research = state.get("research")
    arabic = state["arabic"]
    cutoff = state["cutoff"]
    public_context = state["public_context"]
    if not web_draft.blocks and factual_request and research:
        if publication := publication_reference(factual_request, research.search_terms, web_records, arabic):
            web_draft = publication
    if not web_draft.blocks:
        return {"answer": answer}
    if missing_public_fact and not explicit_web and draft.blocks:
        web_blocks = [
            block.model_copy(update={"citations": [number + len(records) for number in block.citations]})
            for block in web_draft.blocks[:4]
        ]
        web_draft = web_draft.model_copy(update={"blocks": draft.blocks[: 5 - len(web_blocks)] + web_blocks})
        web_records = [*records, *web_records]
    if cutoff and draft.blocks:
        web_draft = web_draft.model_copy(
            update={
                "limitations": " ".join(filter(None, (web_draft.limitations, draft.limitations)))[:500],
            }
        )
    answer = complete_answer(state, web_draft, web_records, "web_search")
    if public_context and public_context.guidance:
        answer["status"] = "partial"
        answer["limitations"] = " ".join(filter(None, (answer["limitations"], public_context.guidance)))
    answer["web_search"] = {"provider": config.web_search, "status": "answered"}
    return {"answer": answer}
