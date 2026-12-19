"""Local web UI and API for evidence lookup and user-supplied business calculations."""

import json
import logging
import re
from collections import deque
from asyncio import BoundedSemaphore, Queue, create_task, gather, sleep, timeout
from contextlib import asynccontextmanager, closing
from hashlib import sha256
from pathlib import Path
from time import monotonic
from typing import Annotated, Literal
from uuid import uuid4

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from starlette.concurrency import run_in_threadpool
from starlette.middleware.trustedhost import TrustedHostMiddleware

from rag.data_tools.rag_library import COUNTRY_TERMS, connect_readonly

from .chat_state import Services
from .feedback import Tickets, KINDS, MODES, digest
from .feedback_store import Store, QueueFull
from .conversation import DEVELOPER_URL, conversational_turn
from .conversation import normalize as normalize_conversation
from .generation import Gemini, Ollama
from .food_decisions import BUDGET_CONFIRMATION
from .indicators import economy_catalog
from .retrieval import HybridRetriever
from .settings import Settings
from .workflow import run_turn
from .session import Sessions, Snapshot
from .private_graph import private_turn, CashRequest
from .runtime import Measurements, PublicCache, index_stamp, policy_context, watch_index

WEB = Path(__file__).with_name("web")
LOG = logging.getLogger("uvicorn.error")
MAX_BODY = 16 * 1024
CHAT_DEADLINE = 45
CHAT_EVENTS = "application/x-ndjson"
ERRORS = {
    "model_budget": (503, "محتاج سؤال أضيق عشان أقدر أتحقق من الإجابة."),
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


class CompanyLookup(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    profile: dict
    question: QuestionText
    include_policy: bool = False
    cash_request: CashRequest | None = None
    period_end: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    currency: str = Field(pattern="^[A-Z]{3}$")
    basis: str = Field(default="actual", min_length=1, max_length=50)


class ScheduleLookup(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    profile: dict
    table_index: int = Field(ge=0)
    row_index: int = Field(ge=0)
    field: str = Field(pattern="^[A-Za-z][A-Za-z0-9_]{0,99}$")


class ChatInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    question: QuestionText
    session: Annotated[str | None, Field(max_length=64)] = None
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
        if isinstance(source, dict):
            if source.get("type") == "verified_calculation":
                events.put_nowait({"type":"verified_calculation","text":source["text"]})
            return
        if source != last_source:
            last_source = source
            events.put_nowait({"type": "search", "source": source})

    async def get_answer():
        try:
            response = await run(report_search)
        except Exception as exc:
            LOG.error("RAG stream failed type=%s", type(exc).__name__)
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


def create_app(
    *, settings: Settings | None = None, retriever=None, transport=None, cash_engine=None, feedback_dir=None
) -> FastAPI:
    config = settings or Settings.load()
    sessions = Sessions()
    metrics = Measurements()
    tickets = Tickets()
    queue = Store(feedback_dir or config.cache / "feedback")

    async def cleanup():
        while True:
            tickets.expire()
            try:
                await run_in_threadpool(queue.purge)
            except Exception:
                LOG.warning("Feedback retention job unavailable")
            await sleep(60)

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        library = retriever if retriever is not None else await run_in_threadpool(HybridRetriever, config.cache)
        application.state.capacity = BoundedSemaphore(4)
        application.state.chat_window = deque()
        application.state.corpus_stats = await run_in_threadpool(corpus_stats, library.database)
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(38, connect=8), transport=transport, follow_redirects=False,
            trust_env=config.provider != "ollama",
        ) as client:
            generator = (
                Ollama(config.ollama_url, config.model, client)
                if config.provider == "ollama" else Gemini(config.api_key, config.model, client)
            )
            planner = (
                Ollama(config.ollama_url, config.planner_model, client)
                if config.provider == "ollama" and config.planner_model else generator
            )
            client.public_cache = PublicCache()
            client.indicator_cache = PublicCache()
            application.state.services = Services(config, library, planner, generator, client, metrics)
            application.state.private_capacity = BoundedSemaphore(2)
            cleaner = create_task(cleanup())
            watcher=None
            if retriever is None:
                application.state.index_stamp=index_stamp(config.cache)
                watcher=create_task(watch_index(application,config.cache,corpus_stats))
            try:
                yield
            finally:
                cleaner.cancel()
                await gather(cleaner, return_exceptions=True)
                if watcher:
                    watcher.cancel()
                    await gather(watcher,return_exceptions=True)
                await client.public_cache.close()
                await client.indicator_cache.close()

    api = FastAPI(title="ESIS evidence chat", lifespan=lifespan, docs_url=None, redoc_url=None)
    api.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
    api.mount("/assets", StaticFiles(directory=WEB), name="assets")

    @api.middleware("http")
    async def response_headers(request: Request, call_next):
        try:
            response = await call_next(request)
        except Exception:
            LOG.error("FinChat request failed. No request contents retained.")
            response = JSONResponse({"detail":"Request failed"},status_code=500)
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
            "public_tables":len(tables.grids) if (tables:=getattr(request.app.state.services.library,"tables",None)) else 0,
            "passage_vectors": len(index.ids)
            if (index := getattr(request.app.state.services.library, "passage_index", None)) is not None
            else 0,
            "model": config.model,
            "provider": config.provider,
            "ready": await request.app.state.services.generator.ready(),
            "api_configured": bool(config.api_key),
            "web_search_provider": config.web_search,
            **request.app.state.corpus_stats,
        }

    @api.get("/api/metrics")
    async def measurements():
        return metrics.summary()

    @api.api_route("/api/feedback", methods=["POST", "DELETE"])
    async def feedback(request: Request):
        if request.headers.get("origin") != f"{request.url.scheme}://{request.url.netloc}":
            raise HTTPException(403, "Local origin required")
        if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
            raise HTTPException(415, "Expected JSON")
        body = await body_limit(request)
        if len(body) > 512:
            raise HTTPException(413, "Report too large")
        try:

            def unique(pairs):
                if len(dict(pairs)) != len(pairs):
                    raise ValueError
                return dict(pairs)

            obj = json.loads(body, object_pairs_hook=unique)
            deleting = request.method == "DELETE"
            if not isinstance(obj, dict) or set(obj) != (
                {"token"} if deleting else {"token", "kind", "mode"}
            ):
                raise ValueError
            token = obj["token"]
            if not isinstance(token, str) or not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
                raise ValueError
            if not deleting:
                kind, mode = obj["kind"], obj["mode"]
                if kind not in KINDS or mode not in MODES:
                    raise ValueError
                key, item = tickets.take(token, mode)
        except (ValueError, TypeError, RecursionError):
            raise HTTPException(400, "Invalid, duplicate or expired feedback") from None
        try:
            if deleting:
                await run_in_threadpool(queue.remove, digest(token))
                return {"removed": True}
            _, route, info = item
            expires = await run_in_threadpool(queue.submit, key, route, info, kind, mode)
        except QueueFull:
            tickets.restore(key, item)
            raise HTTPException(429, "Report queue busy", headers={"Retry-After": "60"}) from None
        except Exception as exc:
            if not deleting:
                tickets.restore(key, item)
            missing = deleting and type(exc) is ValueError
            raise HTTPException(404 if missing else 503, "Feedback unavailable") from None
        metrics.counts["feedback." + route + "." + kind] += 1
        return {"recorded": True, "expires": expires}

    @api.delete("/api/session")
    async def forget(request: Request):
        if request.headers.get("origin") != f"{request.url.scheme}://{request.url.netloc}":
            raise HTTPException(403, "Local origin required")
        sessions.entries.pop(request.headers.get("X-FinChat-Session", ""), None)
        return {"deleted": True}

    @api.post("/api/company/evidence")
    async def private_evidence(request: Request):
        # Keep private workbook lookups out of planning, chat history, web and generation.
        from .company_context import schedule_context

        origin = request.headers.get("origin")
        if origin and origin != f"{request.url.scheme}://{request.url.netloc}":
            raise HTTPException(403, "Use the local FinChat origin.")
        if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
            raise HTTPException(415, "Expected JSON.")
        body = bytearray()
        async for chunk in request.stream():
            if len(body) + len(chunk) > 16 * 1024 * 1024:
                raise HTTPException(413, "Reduce the profile size.")
            body.extend(chunk)
        try:
            data = json.loads(body)
            if "table_index" in data:
                selection = ScheduleLookup.model_validate(data)
                handler = schedule_context
            else:
                selection = CompanyLookup.model_validate(data)

                async def official():
                    return await policy_context(request.app.state.services)

                capacity = request.app.state.private_capacity
                if capacity.locked():
                    raise HTTPException(429, "Busy", headers={"Retry-After": "5"})
                async with capacity:
                    return await private_turn(
                        selection.model_dump(exclude={"include_policy", "cash_request"}),
                        policy=official if selection.include_policy else None,
                        cash_request=selection.cash_request,
                        cash_engine=cash_engine,
                        library=request.app.state.services.library,
                    )
            return await run_in_threadpool(handler, **dict(selection))
        except TimeoutError:
            raise HTTPException(504, "Company lookup timed out") from None
        except (ValueError, TypeError, AttributeError, IndexError, KeyError, ArithmeticError, RecursionError):
            raise HTTPException(422, "Review the company profile and period selection.") from None

    @api.post("/api/chat")
    async def chat(request: Request):
        started = monotonic()
        request_id = uuid4().hex
        nodes = []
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

        # One local process, one bounded window. Never trust client-supplied identity headers.
        window = request.app.state.chat_window
        now = monotonic()
        while window and now - window[0] >= 60:
            window.popleft()
        if len(window) >= 120:
            raise HTTPException(429, "Too many chat requests.", headers={"Retry-After": str(1 + int(60 - now + window[0]))})
        window.append(now)

        services = request.app.state.services
        snapshot = None
        if payload.session is not None:
            snapshot = sessions.get(payload.session) if payload.session else Snapshot()
            if snapshot is None:
                raise HTTPException(409, "Conversation expired. Start a new chat.")
            payload.previous_questions = list(snapshot.history)
            payload.pending_clarification = snapshot.pending

        async def run(report_search):
            try:
                response = await dispatch(report_search)
                if not isinstance(response, JSONResponse) or response.status_code != 200:
                    metrics.counts[f"http.{response.status_code}"] += 1
                    return response
                data = json.loads(response.body)
                from .response_policy import annotate

                annotate(data, services, request_id, payload.question)
                metrics.counts[data["route"] + "." + data["status"]] += 1
                tickets.issue(data, payload.question, nodes, services.library)
                if payload.session and data.get("context_update", {}).get("session") not in {
                    None,
                    payload.session,
                }:
                    sessions.entries.pop(payload.session, None)
                return JSONResponse(data, headers={"X-Request-ID": request_id})
            except Exception as exc:
                LOG.error("rag request=%s last_completed=%s type=%s", request_id, nodes[-1] if nodes else "dispatch", type(exc).__name__)
                raise
            finally:
                metrics.timing("turn", monotonic() - started)

        async def dispatch(report_search):
            from .response_policy import boundary

            if refusal := boundary(payload.question):
                return JSONResponse(refusal)
            if snapshot and (remembered := snapshot.period_result(payload.question) or snapshot.verified_result(payload.question)):
                remembered["context_update"] = {"session": sessions.put(snapshot)}
                return JSONResponse(remembered)
            if snapshot:
                if revised := snapshot.revise_scenario(payload.question):
                    updated = snapshot.advance(payload.question, revised)
                    revised["context_update"] = {"session": sessions.put(updated)}
                    return JSONResponse(revised, headers={"X-Request-ID": request_id})
                answer = None if snapshot.ledger.projects else snapshot.correction(payload.question)
                if answer is None and snapshot.expense:
                    answer = snapshot.expense.followup(payload.question)
                if answer:
                    answer["context_update"] = {"previous_questions": [*snapshot.history, payload.question][-3:],
                                                "pending_clarification": ""}
                    answer["context_update"] = {"session": sessions.put(snapshot.advance(payload.question, answer))}
                    return JSONResponse(answer, headers={"X-Request-ID": request_id})
            capacity = request.app.state.capacity
            if capacity.locked():
                from .concepts import glossary
                from .planner import explicit_sum

                # This route terminates in resolve, before any inference or search.
                if "+" in payload.question:
                    try:
                        addition = explicit_sum(payload.question)
                    except ValueError:
                        addition = None
                    if addition:
                        return await respond(request, payload, started, request_id, report_search, snapshot, services, nodes)

                ar = bool(re.search(r"[ء-ي]", payload.question))
                if definition := glossary(payload.question, request.app.state.services.library, ar):
                    return JSONResponse(definition)
                metrics.counts["busy"] += 1
                return JSONResponse(
                    {"error": {"code": "busy", "message": "السيرفر مشغول. حاول تاني بعد لحظات."}},
                    status_code=429,
                    headers={"Retry-After": "5", "X-Request-ID": request_id},
                )
            async with capacity:
                return await respond(request, payload, started, request_id, report_search, snapshot, services, nodes)

        accepts_events = any(
            value.strip().lower() == CHAT_EVENTS for value in request.headers.get("accept", "").split(",")
        )
        if accepts_events:
            return StreamingResponse(chat_events(run), media_type=CHAT_EVENTS,
                                     headers={"X-Request-ID": request_id, "X-Accel-Buffering": "no"})
        return await run(lambda source: None)

    async def respond(request: Request, payload: ChatInput, started: float, request_id: str, report_search, snapshot, services, nodes):
        # A short confirmation belongs to the active question, even when it also matches small talk.
        confirming = (payload.previous_questions and payload.pending_clarification
                      and BUDGET_CONFIRMATION.fullmatch(normalize_conversation(payload.question)))
        if not confirming and (turn := conversational_turn(payload.question)):
            intent, text = turn
            if payload.pending_clarification and intent == "acknowledgment":
                ctx = ({"session": payload.session} if snapshot else {
                    "previous_questions": payload.previous_questions,
                    "pending_clarification": payload.pending_clarification})
                return JSONResponse({"route": "clarification", "status": "insufficient", "blocks": [],
                                     "limitations": payload.pending_clarification, "sources": [], "references": [],
                                     "context_update": ctx}, headers={"X-Request-ID": request_id})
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
                clarified = snapshot.clarify_flow(payload.question) if snapshot else None
                result = await run_turn(
                    services, clarified or payload.question, payload.country,
                    [] if clarified else previous, "" if clarified else pending, report_search, nodes=nodes,
                    **({"ledger":snapshot.ledger} if snapshot else {})
                )
                turn = result["turn"]
                if code := result.get("error"):
                    status, message = ERRORS[code]
                    answer = JSONResponse({"error": {"code": code, "message": message}}, status_code=status)
                else:
                    answer = result["answer"]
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
        asks = answer["route"] == "clarification" or (
            (financial or answer["route"] in {"opening_budget", "planning", "business_analysis"}) and answer["limitations"].endswith(("؟", "?"))
        )
        followup = answer["limitations"][:250] if asks else ""
        answer["context_update"] = turn.context_update(previous, followup, raw=payload.question if financial else "")
        if answer["route"] == "business_analysis" and turn.remember:
            answer["context_update"] = turn.context_update([], followup)
        if not turn.remember and turn.state == "followup":
            answer["scenario_only"] = True
            answer["context_update"] = turn.context_update(previous, pending)
        if snapshot is not None:
            answer["context_update"] = {"session": sessions.put(snapshot.advance(payload.question, answer,ledger=result.get("updated")))}
        elif answer.get("operation") in {"opening_balance", "break_even"} and answer["status"] == "answered":
            # Upgrade legacy conversations only once a calculation has a validated result.
            state = Snapshot(tuple(previous), pending).advance(payload.question, answer)
            if state.receipt:
                answer["context_update"]["session"] = sessions.put(state)
        LOG.info("rag request=%s context=%s route=%s result=%s web=%s sources=%d elapsed_ms=%.0f",
                 request_id, turn.state, answer["route"], answer["status"],
                 answer.get("web_search", {}).get("status", "skipped"),
                 len(answer["sources"]), 1000 * (monotonic() - started))
        return JSONResponse(answer, headers={"X-Request-ID": request_id})

    return api


app = create_app()
