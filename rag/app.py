"""Local web UI and API for evidence lookup and user-supplied business calculations."""

from asyncio import Queue, create_task, gather, timeout
from contextlib import asynccontextmanager, closing
from hashlib import sha256
import json
import logging
from pathlib import Path
import re
from time import monotonic
from typing import Annotated, Literal
from urllib.parse import urldefrag, urlsplit
from uuid import uuid4

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from starlette.concurrency import run_in_threadpool
from starlette.middleware.trustedhost import TrustedHostMiddleware

from rag.data_tools.rag_library import COUNTRY_TERMS, connect_readonly

from .cash_plan import FINANCIAL_GOAL_PROMPT, cash_plan, is_financial_input, profit_with_exchange_rate
from .book_search import book_list_request, book_query
from .conversation import DEVELOPER_URL, conversational_turn, normalize as normalize_conversation
from .food_decisions import decision_brief, decision_route
from .evidence_guard import (
    guard_draft, investment_question, market_assessment, practical_fallback, review_grounding, school_economics,
)
from .generation import AnswerBlock, Draft, Gemini, GenerationProblem, Ollama, numbers
from .indicators import (
    DIGITS, EGYPT_CPI_ID, EGYPT_CPI_PERIOD, YEAR, annual_request, economy_catalog, egypt_cpi_snapshot_cutoff,
    indicator_match, infer_country, recent_egypt_source,
)
from .planner import execute, plan_research, route_turn
from .retrieval import HybridRetriever
from .settings import Settings
from .turn_context import ResolvedTurn, resolve_turn
from .web_search import WebSearchUnavailable, decide_web, event_sources, public_context_lookup, search_web


WEB = Path(__file__).with_name("web")
LOG = logging.getLogger("uvicorn.error")
MAX_BODY = 16 * 1024
CHAT_DEADLINE = 45
CHAT_EVENTS = "application/x-ndjson"
FOLLOWUP = re.compile(r"^\s*(?:طب\s|طيب\s|وبالنسبه|وبالنسبة|وإيه|وايه|وده\s|أقصد|اقصد|قصدي|يعني قصدي|i mean\b|to clarify\b|what about|and what)", re.I)
YEAR = re.compile(r"\b(?:19|20)\d{2}\b")
ERRORS = {
    "api_key_missing": (503, "ضيف مفتاح Gemini في الإعدادات المحلية وشغّل السيرفر من جديد."),
    "provider_credentials": (503, "راجع مفتاح Gemini وصلاحية استخدامه."),
    "provider_quota": (429, "حصة Gemini وصلت للحد الحالي. جرّب السؤال بعد شوية."),
    "provider_timeout": (504, "رد Gemini اتأخر. جرّب السؤال مرة تانية."),
    "provider_unavailable": (502, "Gemini مش متاح دلوقتي. جرّب السؤال مرة تانية."),
    "ollama_unavailable": (503, "الموديل المحلي مش متاح دلوقتي. اتأكد إن Ollama شغّال."),
    "ollama_model_missing": (503, "الموديل المطلوب مش موجود عند Ollama."),
    "ollama_timeout": (504, "رد الموديل المحلي اتأخر. جرّب السؤال مرة تانية."),
    "incomplete_generation": (502, "الرد ماكملش. جرّب سؤال أقصر أو أكثر تحديدًا."),
    "invalid_grounding": (502, "الرد ما قدرش يربط كل نقطة بالمصادر المتاحة. جرّب تعيد صياغة السؤال."),
}
QuestionText = Annotated[str, Field(min_length=1, max_length=900)]


class ChatInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    question: QuestionText
    scope: Literal["public"] = "public"
    previous_questions: Annotated[list[QuestionText], Field(max_length=3)] = Field(default_factory=list)
    pending_clarification: Annotated[str, Field(max_length=250)] = ""
    country: Annotated[str, Field(pattern=r"^[A-Z]{3}$")] = "EGY"


def frontend_page(directory: Path) -> str:
    entry = directory / "index.html"
    version = sha256()
    for asset in sorted(directory.rglob("*")):
        if asset.is_file() and asset != entry:
            version.update(asset.relative_to(directory).as_posix().encode())
            version.update(asset.read_bytes())
    return entry.read_text(encoding="utf-8").replace("__ASSET_VERSION__", version.hexdigest()[:16])


def retrieval_query(question: str, previous: list[str]) -> str:
    if not previous or not FOLLOWUP.match(question):
        return question
    earlier = previous[-1]
    if YEAR.search(question):
        earlier = YEAR.sub("", earlier)
    return f"{question}\n{earlier}"


def citation(number: int, record: dict) -> dict:
    parsed = urlsplit(record["source"])
    if parsed.scheme != "https" or not parsed.hostname:
        raise ValueError("Non-HTTPS evidence reference")
    excerpt = record["text"]
    if record["origin"] == "curated":
        excerpt = "\n\n".join((record["finding_ar"], record["limit_ar"]))
    return {
        "number": number, "id": record["id"], "title": record["title"], "url": record["source"],
        "origin": record["origin"],
        "kind": record["kind"], "published": record.get("published"), "locator": record["locator"],
        "scope": record.get("scope") or ", ".join(record.get("countries", [])),
        "excerpt": excerpt[:900], "authors": record.get("authors", []),
        "publisher": record.get("publisher"), "license": record.get("license"),
        "rights_holder": record.get("rights_holder"), "modifications": record.get("modifications"),
    }


def reply(draft: Draft, records: list[dict], route: str, related: list[dict] | None = None) -> dict:
    used = sorted({number for block in draft.blocks for number in block.citations})
    return {
        **draft.model_dump(),
        "route": route,
        "sources": [citation(number, records[number - 1]) for number in used],
        "references": [citation(index, item) for index, item in enumerate(related or [], 1)],
    }


def calculated(text, followup, operation):
    return {"status": ("partial" if text else "insufficient") if followup else "answered",
            "route": "calculation", "operation": operation, "blocks": [{"text": text, "citations": []}] if text else [],
            "limitations": followup, "sources": [], "references": []}


def insufficient(message: str) -> Draft:
    return Draft(status="insufficient", blocks=[], limitations=message)


def sourced_books(question: str, records: list[dict]) -> Draft:
    arabic = re.search(r"[\u0621-\u064A]", question)
    message = ("افتح المصدر عشان تقرأ الصفحة اللي جت في البحث وتكمل باقي الكتاب."
               if arabic else "Open a source to read the matched page and continue in the full book.")
    blocks = [
        AnswerBlock(text=" · ".join(part for part in (
            book["title"], book.get("publisher"), str(book.get("published") or "")[:4],
        ) if part), citations=[number])
        for number, book in enumerate(records[:4], 1)
    ]
    return Draft(status="answered", blocks=blocks, limitations=message)


def corpus_stats(database: Path) -> dict:
    with closing(connect_readonly(database)) as db:
        rows, sources = db.execute("SELECT COUNT(*), COUNT(DISTINCT document_id) FROM evidence").fetchone()
        return {
            "indexed_records": rows,
            "searchable_sources": sources,
            "searchable_books": db.execute("SELECT COUNT(*) FROM source_topics WHERE topic = 'type:book-text'").fetchone()[0],
            "annual_observations": db.execute("SELECT COUNT(*) FROM observations").fetchone()[0],
        }


async def body_limit(request: Request) -> bytes:
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > MAX_BODY:
            raise HTTPException(413, "الطلب أكبر من الحجم المسموح.")
        body.extend(chunk)
    return bytes(body)


async def chat_events(run):
    events = Queue()
    last_source = None

    def report_search(source):
        nonlocal last_source
        if source != last_source:
            last_source = source
            events.put_nowait({"type": "search", "source": source})

    async def get_answer():
        try:
            response = await run(report_search)
        except Exception:
            LOG.exception("RAG chat request failed while streaming")
            response = JSONResponse({"detail": "الطلب ماكملش. جرّب تاني."}, status_code=500)
        events.put_nowait({"type": "result", "http_status": response.status_code, "data": json.loads(response.body)})

    task = create_task(get_answer())
    try:
        while True:
            event = await events.get()
            yield json.dumps(event, ensure_ascii=False) + "\n"
            if event["type"] == "result":
                return
    finally:
        task.cancel()
        await gather(task, return_exceptions=True)


def observation_answer(records: list[dict], limitations: list[str], arabic: bool) -> Draft:
    default = ("دي قراءات سنوية تاريخية. للمقارنة برقم شهري راجع تعريف المؤشر والفترة."
               if arabic else "These are historical annual observations.")
    return Draft(
        status="partial" if limitations else "answered",
        blocks=[AnswerBlock(text=record["text"], citations=[index])
                for index, record in enumerate(records, 1)],
        limitations=(" ".join(limitations) or default)[:500],
    )


def create_app(*, settings: Settings | None = None, retriever=None, transport=None) -> FastAPI:
    config = settings or Settings.load()

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        library = retriever if retriever is not None else await run_in_threadpool(HybridRetriever, config.cache)
        application.state.corpus_stats = await run_in_threadpool(corpus_stats, library.database)
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(38, connect=8), transport=transport, follow_redirects=False,
            trust_env=config.provider != "ollama",
        ) as client:
            application.state.library = library
            application.state.web_client = client
            application.state.generator = (
                Ollama(config.ollama_url, config.model, client)
                if config.provider == "ollama" else Gemini(config.api_key, config.model, client)
            )
            application.state.planner = (
                Ollama(config.ollama_url, config.planner_model, client)
                if config.provider == "ollama" and config.planner_model else application.state.generator
            )
            yield

    api = FastAPI(title="ESIS evidence chat", lifespan=lifespan, docs_url=None, redoc_url=None)
    api.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
    api.mount("/assets", StaticFiles(directory=WEB), name="assets")

    @api.middleware("http")
    async def response_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self'; "
            "img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
        )
        if request.url.path == "/" or request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        elif request.url.path.startswith("/assets/"):
            response.headers["Cache-Control"] = "no-cache"
        return response

    @api.get("/")
    def homepage():
        return HTMLResponse(frontend_page(WEB))

    @api.get("/api/status")
    async def status(request: Request):
        return {
            "model": config.model,
            "provider": config.provider,
            "ready": await request.app.state.generator.ready(),
            "api_configured": bool(config.api_key),
            "web_search_provider": config.web_search,
            **request.app.state.corpus_stats,
        }

    @api.post("/api/chat")
    async def chat(request: Request):
        started = monotonic()
        request_id = uuid4().hex
        origin = request.headers.get("origin")
        if origin and origin != f"{request.url.scheme}://{request.url.netloc}":
            raise HTTPException(403, "افتح الشات من نفس عنوان السيرفر المحلي.")
        if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
            raise HTTPException(415, "الطلب لازم يكون بصيغة JSON.")
        raw = await body_limit(request)
        try:
            payload = ChatInput.model_validate_json(raw)
        except ValidationError as exc:
            raise HTTPException(422, "اكتب سؤال من حرف لحد 900 حرف.") from exc
        if payload.country not in COUNTRY_TERMS and payload.country not in economy_catalog():
            raise HTTPException(422, "اختار بلد من البيانات المتاحة.")

        async def run(report_search):
            return await respond(request, payload, started, request_id, report_search)

        accepts_events = any(
            value.strip().lower() == CHAT_EVENTS for value in request.headers.get("accept", "").split(",")
        )
        if accepts_events:
            return StreamingResponse(chat_events(run), media_type=CHAT_EVENTS,
                                     headers={"X-Request-ID": request_id, "X-Accel-Buffering": "no"})
        return await run(lambda source: None)

    async def respond(request: Request, payload: ChatInput, started: float, request_id: str, report_search):
        if turn := conversational_turn(payload.question):
            intent, text = turn
            answer = {
                "status": "answered", "route": "conversation", "intent": intent,
                "blocks": [{"text": text, "citations": []}], "limitations": "",
                "sources": [], "references": [],
            }
            if intent == "identity":
                answer["developer_url"] = DEVELOPER_URL
            return JSONResponse(answer, headers={"X-Request-ID": request_id})

        previous = [item for item in payload.previous_questions if not conversational_turn(item)]
        pending = payload.pending_clarification
        if pending and (conversational_turn(pending) or normalize_conversation(pending) in {
            normalize_conversation(item) for item in payload.previous_questions
        }):
            pending = ""
        try:
            async with timeout(CHAT_DEADLINE):
                currency_result = profit_with_exchange_rate(payload.question, previous)
                if currency_result is not None:
                    turn = ResolvedTurn(payload.question, False)
                    answer = calculated(*currency_result)
                elif not previous and not pending and is_financial_input(payload.question):
                    turn = ResolvedTurn(payload.question, False, "clarify", clarification=FINANCIAL_GOAL_PROMPT)
                    answer = reply(insufficient(turn.clarification), [], "clarification")
                else:
                    turn = await resolve_turn(request.app.state.planner, payload.question, previous, pending,
                                              semantic=config.semantic_planner)
                    if turn.clarification:
                        answer = reply(insufficient(turn.clarification), [], "clarification")
                    else:
                        answer = await answer_turn(request, payload, turn, previous, report_search)
        except TimeoutError:
            message = ("الرد أخد وقت أطول من المتوقع. جرّب تاني."
                       if re.search(r"[ء-ي]", payload.question) else "The reply took too long. Please try again.")
            LOG.info("rag request=%s result=deadline elapsed_ms=%.0f", request_id, 1000 * (monotonic() - started))
            return JSONResponse({"error": {"code": "chat_deadline", "message": message}}, status_code=504,
                                headers={"X-Request-ID": request_id})
        if isinstance(answer, JSONResponse):
            LOG.info("rag request=%s context=%s http=%s elapsed_ms=%.0f",
                     request_id, turn.state, answer.status_code, 1000 * (monotonic() - started))
            answer.headers["X-Request-ID"] = request_id
            return answer
        financial = answer["route"] in {"calculation", "calculation_and_retrieval", "cash_plan"}
        asks = answer["route"] == "clarification" or (financial and answer["limitations"].endswith(("؟", "?")))
        followup = answer["limitations"][:250] if asks else ""
        answer["context_update"] = turn.context_update(previous, followup, raw=payload.question if financial else "")
        LOG.info("rag request=%s context=%s route=%s result=%s web=%s sources=%d elapsed_ms=%.0f",
                 request_id, turn.state, answer["route"], answer["status"],
                 answer.get("web_search", {}).get("status", "skipped"),
                 len(answer["sources"]), 1000 * (monotonic() - started))
        return JSONResponse(answer, headers={"X-Request-ID": request_id})

    async def answer_turn(request: Request, payload: ChatInput, turn: ResolvedTurn, history: list[str], report_search):
        library = request.app.state.library
        explicit_web, question = turn.explicit_web, turn.question
        arabic = bool(re.search(r"[ء-ي]", question))
        raw_question = payload.question
        calculation_history = list(turn.prior) if config.semantic_planner else history
        previous = history if not config.semantic_planner or turn.state == "fallback" else []
        query = retrieval_query(question, previous) if previous and not explicit_web else question
        country = infer_country(question, infer_country(query, payload.country))
        public_context = public_context_lookup(raw_question, country)
        if turn.observations:
            report_search("knowledge_base")
            observed = {}
            limitations = []
            for scoped in turn.observations:
                metric = await run_in_threadpool(indicator_match, library.database, scoped, country)
                if metric:
                    observed.update((item["id"], item) for item in metric.records)
                    if metric.message:
                        limitations.append(metric.message)
            if len(observed) > 4:
                ask = ("اختار لحد أربع قراءات عشان أقارنهم في رد واحد."
                       if arabic else "Choose up to four observations to compare in one reply.")
                return reply(insufficient(ask), [], "clarification")
            if observed:
                records = list(observed.values())
                return reply(observation_answer(records, limitations, arabic), records, "historical_indicator")
        cutoff = egypt_cpi_snapshot_cutoff(query, country)
        metric = None
        pure_observation = (
            not explicit_web and not cutoff and set(numbers(query)) <= set(YEAR.findall(query.translate(DIGITS)))
            and annual_request(query, "", arabic=arabic)
        )
        if pure_observation:
            report_search("knowledge_base")
            metric = await run_in_threadpool(indicator_match, library.database, query, country, current_turn=question)
            if metric and metric.records and not metric.message:
                records = list(metric.records)
                return reply(observation_answer(records, [], arabic), records, "historical_indicator")
        calculation = None
        facet = "general"
        plan = None
        research = None
        evidence_request = ""
        cash_fallback = None if explicit_web else cash_plan(raw_question, calculation_history)
        if config.semantic_planner and not explicit_web and not cutoff and not book_list_request(query):
            plan, amounts, evidence_request = await route_turn(request.app.state.planner, raw_question,
                                                                calculation_history)
            if plan:
                facet = plan.facet
                if plan.operation != "none" and plan.intent in {"calculate", "mixed"}:
                    if cash_fallback and plan.operation in {"fund_expansion", "saving", "save_time", "surplus"}:
                        plan = plan.model_copy(update={"operation": "fund_expansion"})
                        calculation = cash_fallback
                    else:
                        calculation = execute(plan, amounts, raw_question)
                    if plan.intent == "calculate":
                        return calculated(*calculation, plan.operation)
        if not calculation and cash_fallback and (not plan or plan.intent == "calculate" or not any(ch.isdigit() for ch in raw_question)):
            answer = calculated(*cash_fallback, "fund_expansion")
            if not config.semantic_planner:
                answer["route"] = "cash_plan"
            return answer
        def complete_answer(draft, records, route, related=None):
            answer = reply(draft, records, route, related)
            if facet != "general":
                answer["facet"] = facet
            if calculation:
                arithmetic = calculated(*calculation, plan.operation)
                answer["blocks"] = arithmetic["blocks"] + answer["blocks"]
                answer["route"] = "calculation_and_retrieval"
                answer["operation"] = arithmetic["operation"]
                answer["limitations"] = " ".join(filter(None, (arithmetic["limitations"], answer["limitations"])))
                if draft.status == "insufficient" or arithmetic["status"] != "answered":
                    answer["status"] = "partial" if answer["blocks"] else "insufficient"
            return answer

        async def with_web_fallback(draft, records, route, related=None):
            answer = complete_answer(draft, records, route, related)
            if public_context:
                answer["limitations"] = " ".join(filter(None, (answer["limitations"], public_context.guidance)))

            def explain(note):
                answer["limitations"] = " ".join(filter(None, (answer["limitations"], note)))
                return answer

            if config.web_search == "off":
                if explicit_web or not answer["blocks"]:
                    note = "بحث الويب مقفول في الإعدادات." if arabic else "Web search is disabled in settings."
                    return explain(note)
                return answer
            missing_public_fact = bool(draft.status == "partial" and research and research.deliverable == "fact")
            if (draft.blocks and not (explicit_web or missing_public_fact)) or calculation is not None:
                return answer
            resolved_request = research.request if research and research.deliverable == "fact" else ""
            public_method = bool(research and research.deliverable == "method")
            public_assessment = bool(research and research.deliverable == "assessment")
            lookup_question = public_context.question if public_context else question
            verified_query = ""
            answer_history = [] if public_context else previous
            search_history = answer_history
            if cutoff and records:
                lookup_question = (
                    f"إيه آخر قراءة رسمية منشورة للتضخم العام السنوي في مصر في المدن حتى {cutoff.isoformat()}؟ اذكر شهر الرصد."
                    if arabic else
                    f"What was Egypt's latest published official urban headline year-over-year inflation as of {cutoff.isoformat()}? State the observation month."
                )
                verified_query = (f"Central Bank of Egypt official headline CPI inflation latest release "
                                  f"as of {cutoff.isoformat()} {EGYPT_CPI_PERIOD:%B %Y}")
                search_history = [*previous, question]
            decision = await decide_web(request.app.state.planner, lookup_question, search_history, country,
                                        resolved_request=resolved_request, verified_query=verified_query,
                                        allow_method=public_method, allow_assessment=public_assessment,
                                        missing_detail=draft.limitations if missing_public_fact else "",
                                        privacy_context=[*calculation_history, raw_question],
                                        event_reference=turn.event_reference, explicit=explicit_web,
                                        public_context=public_context)
            if decision is None:
                if answer["blocks"] or answer["limitations"]:
                    return answer
                return explain("ممكن تحدد اسم النشاط أو الجهة أو الفترة اللي عايز تتحقق منها؟"
                               if arabic else "Which business activity, organization, or time period should I check?")
            if decision.action == "private":
                if answer["blocks"] or answer["limitations"]:
                    return answer
                return explain("عشان أجاوب على حاجة تخص نشاطك، ابعت التفاصيل اللي تحب نحللها هنا."
                               if arabic else "To answer a question about your business, share the details you want to analyze here.")
            if decision.action == "clarify":
                if draft.blocks:
                    return answer
                return complete_answer(insufficient(decision.followup), [], "clarification")
            report_search("web")
            answer["web_search"] = {"provider": config.web_search, "status": "not_found"}
            try:
                web_records = await search_web(request.app.state.web_client, config.web_search, decision.query,
                                               key=config.ollama_search_key)
            except WebSearchUnavailable:
                answer["web_search"]["status"] = "unavailable"
                note = "بحث الويب غير متاح دلوقتي." if arabic else "Web search is temporarily unavailable."
                return explain(note)
            if not draft.blocks and not public_context:
                note = ("بحثت على النت. المصادر اللي عندي ما فيهاش دليل مباشر كفاية للإجابة على السؤال ده. "
                        "لو معاك اسم تقرير أو جهة معينة ابعته عشان أضيّق البحث."
                        if arabic else "I searched the web, and the results did not confirm the answer. A report name or publisher would help narrow the search.")
                answer["limitations"] = " ".join(filter(None, (answer["limitations"], note)))
            elif draft.blocks:
                note = ("بحثت على النت، والنتائج ما أكدتش معلومات إضافية."
                        if arabic else "I searched the web, and the results did not verify any additional information.")
                answer["limitations"] = " ".join(filter(None, (answer["limitations"], note)))
            if turn.event_reference:
                web_records = event_sources(web_records, turn.event_reference)
            if public_context:
                web_records = public_context.official_sources(web_records)
            if not web_records:
                if public_context:
                    return explain("بحثت عن البيان الرسمي ولسه محتاج مصدر يؤكد القرار وتاريخه."
                                   if arabic else "I searched for the official release and still need a source confirming the decision and date.")
                return answer
            if cutoff and records:
                official = urldefrag(records[0]["source"]).url
                match = next((item for item in web_records if urldefrag(item["source"]).url == official), None)
                if match:
                    answer = complete_answer(draft, [match], "web_search")
                    answer["web_search"] = {"provider": config.web_search, "status": "answered"}
                    return answer
            try:
                mode = "assessment" if public_assessment else "method" if public_method else "look_up"
                web_draft = await request.app.state.generator.respond(
                    lookup_question, answer_history, web_records, context={"evidence_mode": mode},
                )
            except GenerationProblem:
                return answer
            web_draft = guard_draft(web_draft, web_records, query, country, arabic)
            if web_draft.blocks:
                web_draft = await review_grounding(request.app.state.planner, web_draft, web_records,
                                                   lookup_question, decision.query, answer_history, country, lookup=mode == "look_up")
            if not web_draft.blocks:
                return answer
            if missing_public_fact and not explicit_web and draft.blocks:
                web_blocks = [
                    block.model_copy(update={"citations": [number + len(records) for number in block.citations]})
                    for block in web_draft.blocks[:4]
                ]
                web_draft = web_draft.model_copy(update={"blocks": draft.blocks[:5 - len(web_blocks)] + web_blocks})
                web_records = [*records, *web_records]
            if cutoff and draft.blocks:
                web_draft = web_draft.model_copy(update={
                    "limitations": " ".join(filter(None, (web_draft.limitations, draft.limitations)))[:500],
                })
            answer = complete_answer(web_draft, web_records, "web_search")
            if public_context and public_context.guidance:
                answer["status"] = "partial"
                answer["limitations"] = " ".join(filter(None, (answer["limitations"], public_context.guidance)))
            answer["web_search"] = {"provider": config.web_search, "status": "answered"}
            return answer

        if public_context and calculation is None:
            return await with_web_fallback(insufficient(""), [], "retrieval")
        if cutoff and (record := library.by_id.get(EGYPT_CPI_ID)):
            if not explicit_web:
                report_search("knowledge_base")
            text = record["finding_ar"] if arabic else record["text"].split("\n")[-2]
            if arabic:
                text = f"{record['title']}. {text}"
            note = (f"دي قراءة منشورة عن الشهر السابق. لحد {cutoff.isoformat()} الشهر الجاري لسه ما اكتملش."
                    if arabic else f"The current month had not ended as of {cutoff.isoformat()}.")
            draft = Draft(status="partial", blocks=[AnswerBlock(text=text, citations=[1])], limitations=note)
            return await with_web_fallback(draft, [record], "dated_indicator")
        if explicit_web:
            return await with_web_fallback(insufficient(""), [], "retrieval")
        if economics := school_economics(query, country, library, arabic):
            report_search("knowledge_base")
            draft, records = economics
            return complete_answer(draft, records, "school_economics")
        if investment := investment_question(query, country, library, arabic):
            report_search("knowledge_base")
            draft, records = investment
            return complete_answer(draft, records, "investment_climate")
        if recent := library.by_id.get(recent_egypt_source(query, country)):
            report_search("knowledge_base")
            answer = Draft(status="answered", blocks=[AnswerBlock(text=recent["finding_ar"], citations=[1])],
                           limitations=recent["limit_ar"])
            return complete_answer(answer, [recent], "dated_indicator")
        if metric is None:
            metric = await run_in_threadpool(indicator_match, library.database, query, country, current_turn=question)
        if metric:
            report_search("knowledge_base")
            if metric.records:
                records = list(metric.records)
                answer = observation_answer(records, [metric.message] if metric.message else [], arabic)
                return complete_answer(answer, records, "historical_indicator")
            related = [library.by_id[metric.reference]] if metric.reference in library.by_id else []
            return await with_web_fallback(insufficient(metric.message), [], "indicator_unavailable", related)

        evidence_query = evidence_request or query
        if config.semantic_planner and calculation is None and not book_list_request(query):
            research = await plan_research(request.app.state.planner, question, previous)
            if research and research.clarification:
                return complete_answer(insufficient(research.clarification), [], "clarification")
        lookup = bool(research and research.deliverable == "fact")
        search_terms = research.search_terms if research else ""
        report_search("knowledge_base")
        if research and research.deliverable == "assessment":
            if brief := market_assessment(question, country, library, arabic):
                draft, records = brief
                return complete_answer(draft, records, "market_assessment")
        if plan and not lookup and (facet != "general" or not search_terms) and isinstance(library, HybridRetriever):
            facet = await run_in_threadpool(library.check_facet, evidence_query, country, facet)
        if (search_terms or lookup) and isinstance(library, HybridRetriever):
            retrieved = await run_in_threadpool(library.search, evidence_query, country, facet=facet,
                                                search_terms=search_terms, use_decision_profile=not lookup)
        elif facet == "general":
            retrieved = await run_in_threadpool(library.search, evidence_query, country)
        else:
            retrieved = await run_in_threadpool(library.search, evidence_query, country, facet=facet)

        if not retrieved:
            return await with_web_fallback(insufficient(""), [], "retrieval")
        if book_list_request(query):
            return complete_answer(sourced_books(question, retrieved), retrieved, "book_lookup")
        if research and research.deliverable == "method":
            if direct := practical_fallback(retrieved, question, arabic, facet, method_only=True, direct_only=True):
                return complete_answer(direct, retrieved, "evidence_card")
        route = decision_route(query) if facet == "general" and not lookup else None
        brief_route = f"food_{route}" if route in {"branch", "profit"} else route
        fallback_query = f"{evidence_query}\n{search_terms}" if search_terms else evidence_query
        async def grounded_fallback():
            if lookup:
                return None
            fallback = practical_fallback(retrieved, fallback_query, arabic, facet,
                                          method_only=bool(research and research.deliverable == "method"))
            if fallback and research:
                fallback = await review_grounding(request.app.state.planner, fallback, retrieved, question,
                                                  research.request, previous, country, lookup=False)
            return fallback if fallback and fallback.blocks else None

        try:
            generated_context = {"facet":facet}
            if research:
                generated_context["requested_deliverable"] = research.request
                generated_context["evidence_mode"] = {"fact": "look_up", "method": "method",
                                                     "assessment": "assessment"}.get(research.deliverable, "explain")
            if calculation:
                generated_context["calculation_already_displayed"] = calculation[0]
            if evidence_request:
                generated_context["evidence_request"] = evidence_request
            draft = await request.app.state.generator.respond(question, previous, retrieved, context=generated_context)
        except GenerationProblem as exc:
            if brief := decision_brief(route, question, retrieved):
                return complete_answer(brief, retrieved, brief_route)
            if book_query(query):
                brief = sourced_books(question, retrieved)
                brief.status = "partial"
                return complete_answer(brief, retrieved, "book_lookup")
            if config.provider == "ollama" and exc.code in {"incomplete_generation", "invalid_grounding"}:
                if fallback := await grounded_fallback():
                    return complete_answer(fallback, retrieved, "evidence_card")
                return await with_web_fallback(insufficient(""), [], "retrieval")
            if calculation:
                return complete_answer(insufficient(""), [], "retrieval")
            status_code, message = ERRORS[exc.code]
            return JSONResponse({"error": {"code": exc.code, "message": message}}, status_code=status_code)
        draft = guard_draft(draft, retrieved, query, country, arabic)
        if research and draft.blocks:
            draft = await review_grounding(request.app.state.planner, draft, retrieved, question,
                                           research.request, previous, country, lookup=lookup)
        if brief := decision_brief(route, question, retrieved, draft):
            return complete_answer(brief, retrieved, brief_route)
        if draft.status == "insufficient":
            if fallback := await grounded_fallback():
                return complete_answer(fallback, retrieved, "evidence_card")
            draft = insufficient("")
        return await with_web_fallback(draft, retrieved, "retrieval")

    return api


app = create_app()
