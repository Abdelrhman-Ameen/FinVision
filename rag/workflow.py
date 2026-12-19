"""FinChat's request-local LangGraph. FastAPI owns the deadline and HTTP response."""

import re
from time import monotonic
from functools import wraps
from asyncio import gather
from collections.abc import Callable

from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from langgraph.types import Send
from langsmith import tracing_context
from starlette.concurrency import run_in_threadpool

from .book_search import book_list_request, book_query
from . import business
from .ledger import Ledger
from .reasoning import interpret
from .facts import extract_facts
from .cash_plan import FINANCIAL_GOAL_PROMPT, MONTHS, cash_plan, is_financial_input, profit_with_exchange_rate, target_in_reply
from .chat_answers import (
    calculated,
    candidate,
    complete_answer,
    insufficient,
    observation_answer,
    reply,
    sourced_books,
)
from .chat_state import ChatState, ObservationTask, Services, TurnInput, TurnOutput
from .evidence_guard import (
    guard_draft,
    METHOD_REQUEST,
    market_assessment,
    practical_fallback,
    review_grounding,
    report_sources,
    school_economics,
    select_method,
    study_summary,
)
from .transactions import compute_lot, lot_contract
from .concepts import glossary
from .financial_scenarios import calculate_scenarios, operating_scenario
from .food_decisions import opening_intent, decision_brief, decision_route, opening_balance, opening_budget_brief, shop_budget
from .generation import AnswerBlock, Draft, GenerationProblem, inference_budget, remaining_calls, numbers, propose_pilot, planning_step
from .indicators import (
    DIGITS,
    EGYPT_CPI_ID,
    annual_request,
    egypt_cpi_snapshot_cutoff,
    indicator_match,
    infer_country,
    recent_egypt_source,
)
from .planner import unified_plan, collect_amounts, explicit_sum, normalize_amounts, execute, plan_research, requested_public_research, route_turn, tax_basis_mismatch
from .retrieval import HybridRetriever
from .turn_context import ResolvedTurn, reference_text, resolve_turn
from .web_search import WEB_COMMAND, imf_projection_plan, imf_projection, public_context_lookup, public_research_query
from .web_workflow import after_verification, approve_search, finish_web, local_guidance, search_public, verify_web

FOLLOWUP = re.compile(
    r"^\s*(?:طب\s|طيب\s|وبالنسبه|وبالنسبة|وإيه|وايه|وده\s|أقصد|اقصد|قصدي|يعني قصدي|i mean\b|to clarify\b|what about|and what)",
    re.I,
)
YEAR = re.compile(r"\b(?:19|20)\d{2}\b")


def retrieval_query(question: str, previous: list[str]) -> str:
    if not previous or not FOLLOWUP.match(question):
        return question
    earlier = previous[-1]
    if YEAR.search(question):
        earlier = YEAR.sub("", earlier)
    return f"{question}\n{earlier}"


async def mixed_tasks(question, deps, market):
    """Bind arithmetic, dated observations and methods to separate input spans."""
    from .cash_plan import normalize
    from .indicators import known_metrics
    from .planner import BREAK_EVEN_REQUEST, unified_plan

    if not deps.config.semantic_planner or not isinstance(deps.library, HybridRetriever):
        return None
    parts = [part.strip() for part in re.split(r"[؟?]\s*", question) if part.strip()]
    if not 2 <= len(parts) <= 3 or len(collect_amounts(parts[0], [])) < 2:
        return None
    if not BREAK_EVEN_REQUEST.search(normalize(parts[0])) and not re.search(
        r"كام|احسب|صافي|profit|margin|how (?:much|many)", normalize(parts[0]), re.I
    ):
        return None
    tasks = [p for part in parts[1:] for p in re.split(
        r"\s+(?:و(?=إزاي|ازاي|كيف|إمتى)|and (?=how\b))",part, flags=re.I)]
    dated = [p for p in tasks if known_metrics(p) and re.search(r"\b(?:19|20)\d\d\b", normalize(p))]
    methods = [p for p in tasks if METHOD_REQUEST.search(p) and p not in dated]
    if len(dated) != 1 or len(methods) > 1 or len(methods) + 1 != len(tasks):
        return None
    ar = bool(re.search(r"[ء-ي]",question))
    plan, amounts, _, _ = await unified_plan(deps.planner, parts[0], [])
    if not plan or plan.intent != "calculate" or plan.operation == "none":
        return None
    receipt, blocks, records, missing = {}, [], [], []
    text, error = execute(plan, amounts, parts[0], receipt=receipt)
    if error:
        missing.append(error)
    country = infer_country(dated[0], market)
    match = await run_in_threadpool(indicator_match, deps.library.database, dated[0], country)
    if match and match.records:
        records.extend(match.records)
        blocks.extend(observation_answer(match.records, [], ar).blocks)
    if not match or not match.records or match.message:
        missing.append((match and match.message) or ("القراءة السنوية غير متاحة." if ar else "Annual reading unavailable."))
    if methods:
        selected = await select_method(deps.planner, deps.library, methods[0], "general", country, ar)
        if selected:
            draft, cards = selected
            for block in draft.blocks:
                blocks.append(AnswerBlock(text=block.text, citations=[i+len(records) for i in block.citations]))
            records.extend(cards)
        else:
            missing.append("ما لقيتش طريقة موثقة للجزء العملي." if ar else "No supported method was found.")
    if len(blocks) > 5:
        missing.append("تم اختصار النتائج." if ar else "Additional readings were omitted.")
    status = "insufficient" if not (blocks or text) else "partial" if missing else "answered"
    answer = reply(Draft(blocks=blocks[:5], status=status, limitations=" ".join(missing)[:500]),
                   records, "calculation_and_retrieval")
    answer["operation"] = plan.operation
    if text:
        answer["blocks"].insert(0, {"text": text, "citations": []})
    if receipt:
        answer["calculation"] = receipt
    return answer


async def resolve(state: ChatState, runtime: Runtime[Services]):
    deps = runtime.context
    question, previous, pending = state["raw_question"], state["history"], state["pending"]
    try:
        normalize_amounts(question)
    except ValueError:
        prompt = ("اكتب المبلغ بالأرقام من غير فواصل آلاف، واستخدم نقطة للكسور وحدد العملة."
                  if re.search(r"[ء-ي]", question) else "Please use digits, a decimal point and a currency, without grouping separators.")
        return {"turn": ResolvedTurn(question, False, "clarify", remember=False),
                "answer": reply(insufficient(prompt), [], "clarification")}
    if addition := explicit_sum(question):
        receipt, message = addition
        if receipt is None:
            return {"turn": ResolvedTurn(question, False, "clarify", remember=False),
                    "answer": reply(insufficient(message), [], "clarification")}
        answer = calculated(message, "", receipt["kind"])
        answer["calculation"] = receipt
        return {"turn": ResolvedTurn(question, False), "answer": answer}
    if deps.config.semantic_planner and deps.config.provider == "ollama" and isinstance(deps.library, HybridRetriever):
        from .objectives import compound
        if combined := await compound(question, deps, state["market"]):
            return {"turn": ResolvedTurn(question, False), "answer": combined}
    if not WEB_COMMAND.match(reference_text(question)) and (combined := await mixed_tasks(question, deps, state["market"])):
        return {"turn": ResolvedTurn(question, False), "answer": combined}
    if (isinstance(deps.library, HybridRetriever) and not pending and not previous
            and not collect_amounts(question, []) and not WEB_COMMAND.match(reference_text(question))
            and not re.search(r"دراس|تقرير|بيانات|حسب|ارباح فعلي|حاليا|دلوقتي|متوسط|احصا|نسبه|كم |كام|بحث|[0-9٠-٩]", reference_text(question))
            and re.search(r"بيكسب|بتكسب|مربح|افتح فرع|نفتح فرع",reference_text(question))):
        from .food_decisions import search_profile
        route = decision_route(question)
        ids, _, _ = search_profile(route, state["market"])
        records = [deps.library.by_id[key] for key in ids if key in deps.library.by_id]
        if route and (draft := decision_brief(route, question, records)):
            if route == "profit":
                draft.limitations = "الربحية مش مضمونة. " + draft.limitations
            return {"turn": ResolvedTurn(question, False), "answer": reply(draft, records, "evidence_card")}
    if (deps.config.semantic_planner and not WEB_COMMAND.match(reference_text(question))
            and not requested_public_research(question)[0] and (scenario := operating_scenario(question))):
        return {"turn": ResolvedTurn(question, False), "answer": scenario}
    if definition := glossary(question, deps.library, bool(re.search(r"[ء-ي]", question))):
        return {"turn": ResolvedTurn(question, False), "answer": definition}
    requests = imf_projection_plan(question)
    if requests is not None and deps.config.web_search != "off":
        ar = bool(re.search(r"[ء-ي]",question))
        if requests:
            runtime.stream_writer("web")
        resolved = await gather(*(imf_projection(deps.web_client, *spec, arabic=ar) for spec in requests))
        records, blocks = [], []
        for result in resolved:
            if result:
                text, record = result
                records.append(record)
                blocks.append(AnswerBlock(text=text, citations=[len(records)]))
        full = bool(blocks) and len(blocks) == len(requests)
        note = "" if full else (
            "ما قدرتش أوثّق كل المؤشرات بالوحدة المطلوبة. المتاح إجمالي الناتج أو نصيب الفرد بالدولار، والنمو الحقيقي بالنسبة المئوية."
            if ar else "Could not verify every requested measure. Supported series are total or per capita GDP in USD and real growth in percent.")
        status = "answered" if full else "partial" if blocks else "insufficient"
        draft = Draft(status=status, blocks=blocks, limitations=note)
        answer = reply(draft, records, "web_search" if requests else "clarification")
        if requests:
            answer["web_search"] = {"provider": "imf", "status": status}
        return {"turn": ResolvedTurn(question, False), "answer": answer}
    from .table_answers import eligible, followup

    if getattr(deps.library, "tables", None) and not WEB_COMMAND.match(reference_text(question)):
        scoped = followup(question, previous)
        if eligible(scoped) and len(scoped) <= 900:
            turn = (
                ResolvedTurn(scoped, False, "followup", (previous[-1],))
                if scoped != question
                else ResolvedTurn(question, False)
            )
            return {"turn": turn, "table_request": True}
    if balance := opening_balance(question, previous, pending):
        return {
            "turn": ResolvedTurn(question, False, "followup", (previous[-1],)),
            "answer": calculated(balance, "", "opening_balance"),
        }
    if budget := shop_budget(question, previous, pending):
        prior = tuple(previous[-1:]) if previous and not opening_intent(reference_text(question)) else ()
        turn = ResolvedTurn(budget.subject, False, "followup" if prior else "standalone", prior)
        suggestion = ""
        if not prior and deps.config.provider == "ollama" and deps.config.semantic_planner:
            suggestion = await planning_step(deps.planner, question, budget.arabic, opening=True)
        answer = opening_budget_brief(budget, deps.library, suggestion)
        if answer["sources"]:
            runtime.stream_writer("knowledge_base")
        return {"turn": turn, "answer": answer}
    if (deps.config.semantic_planner and deps.config.provider == "ollama"
            and isinstance(deps.library, HybridRetriever) and not WEB_COMMAND.match(reference_text(question))
            and business.eligible(question, state["ledger"]) and not requested_public_research(question)[0]):
        # A new self-contained case must not inherit operands or a stale clarification.
        return {"turn": ResolvedTurn(question, False)}
    if previous and not WEB_COMMAND.match(reference_text(question)):
        # A follow-up with an explicit target and time horizon can use verified cash flows directly.
        current = reference_text(question)
        if MONTHS.search(current) and target_in_reply(current) is not None and not requested_public_research(question)[0]:
            result = cash_plan(question, previous)
            if result and not any(x in current for x in ("وازاي", "وكيف", "وايه")):
                return {"turn": ResolvedTurn(question, False, "followup", (previous[-1],)),
                        "answer": calculated(*result, "fund_expansion")}
        if (len(numbers(previous[-1])) >= 2 and re.search(r"حسب|حسبه|الحسبه|احسب|calculat|compar", current, re.I)
                and (mismatch := tax_basis_mismatch(question))):
            return {"turn": ResolvedTurn(question, False, "followup", (previous[-1],)),
                    "answer": calculated("", mismatch, "none")}
    currency = profit_with_exchange_rate(question, previous)
    if currency is not None:
        return {"turn": ResolvedTurn(question, False), "answer": calculated(*currency)}
    if not previous and not pending and is_financial_input(question):
        turn = ResolvedTurn(question, False, "clarify", clarification=FINANCIAL_GOAL_PROMPT)
    else:
        turn = await resolve_turn(
            deps.planner, question, previous, pending, semantic=deps.config.semantic_planner
        )
    if turn.clarification:
        return {"turn": turn, "answer": reply(insufficient(turn.clarification), [], "clarification")}
    if turn.observations:
        runtime.stream_writer("knowledge_base")
    return {"turn": turn}


async def public_table(state: ChatState, runtime: Runtime[Services]):
    from .table_answers import answer_table

    runtime.stream_writer("knowledge_base")
    deps = runtime.context
    return {"answer": await answer_table(deps.library, deps.planner, state["turn"].question)}


def route_observations(state: ChatState):
    if state.get("table_request"):
        return "public_table"
    if "answer" in state:
        return END
    turn = state["turn"]
    if not turn.observations:
        return "observations"
    # observation_parts permits two or three independent, fully scoped clauses.
    country = infer_country(turn.question, state["market"])
    return [
        Send("read_observation", ObservationTask(index=i, question=q, country=country))
        for i, q in enumerate(turn.observations)
    ]


async def read_observation(state: ObservationTask, runtime: Runtime[Services]):
    match = await run_in_threadpool(
        indicator_match, runtime.context.library.database, state["question"], state["country"]
    )
    return {"observations_found": [(state["index"], match)]}


async def observations(state: ChatState, runtime: Runtime[Services]):
    library, config = runtime.context.library, runtime.context.config
    turn, history = state["turn"], state["history"]
    explicit_web, question = turn.explicit_web, turn.question
    arabic = bool(re.search(r"[ء-ي]", question))
    raw_question = state["raw_question"]
    calculation_history = list(turn.prior) if config.semantic_planner else history
    previous = history if not config.semantic_planner or turn.state == "fallback" else []
    query = retrieval_query(question, previous) if previous and not explicit_web else question
    country = infer_country(question, infer_country(query, state["market"]))
    public_context = public_context_lookup(
        raw_question, country, independent_analysis=explicit_web, include_guidance=not explicit_web
    )
    if not public_context and config.web_search != "off":
        public_context = public_context_lookup(question, country, independent_analysis=True, include_guidance=False)
    if turn.observations:
        observed = {}
        limitations = []
        # Parallel reads may finish out of order. Keep citations in question order.
        for _, metric in sorted(state["observations_found"], key=lambda item: item[0]):
            if metric is None:
                limitations.append("قراءة غير متاحة." if arabic else "An observation was unavailable.")
            else:
                observed.update((item["id"], item) for item in metric.records)
                if metric.message:
                    limitations.append(metric.message)
        if len(observed) > 4:
            ask = (
                "اختار لحد أربع قراءات عشان أقارنهم في رد واحد."
                if arabic
                else "Choose up to four observations to compare in one reply."
            )
            return {"answer": reply(insufficient(ask), [], "clarification")}
        if observed:
            records = list(observed.values())
            return {
                "answer": reply(
                    observation_answer(records, limitations, arabic), records, "historical_indicator"
                )
            }
        # Reprocessing the joined text could pair one clause's country with another's year.
        message = " ".join(limitations) or (
            "القراءات المطلوبة مش متاحة في البيانات الحالية."
            if arabic
            else "The requested observations are unavailable in this snapshot."
        )
        return {"answer": reply(insufficient(message[:500]), [], "indicator_unavailable")}
    cutoff = egypt_cpi_snapshot_cutoff(query, country)
    metric = None
    pure_observation = (
        not explicit_web
        and not cutoff
        and set(numbers(query)) <= set(YEAR.findall(query.translate(DIGITS)))
        and annual_request(query, "", arabic=arabic)
    )
    if pure_observation:
        runtime.stream_writer("knowledge_base")
        metric = await run_in_threadpool(
            indicator_match, library.database, query, country, current_turn=question
        )
        if metric and metric.records and not metric.message:
            records = list(metric.records)
            return {"answer": reply(observation_answer(records, [], arabic), records, "historical_indicator")}

    return dict(
        arabic=arabic,
        query=query,
        previous=previous,
        country=country,
        cutoff=cutoff,
        metric=metric,
        calculation_history=calculation_history,
        public_context=public_context,
    )


def calculation_route(state, runtime: Runtime[Services]):
    if "answer" in state or "error" in state:
        return END
    q = state["turn"].question
    if (runtime.context.config.provider == "ollama" and runtime.context.config.semantic_planner
            and not state["turn"].explicit_web and lot_contract(q) and len(collect_amounts(q,[])) >= 4
            and not requested_public_research(q)[0]):
        return "lot_result"
    deps = runtime.context
    if (deps.config.provider == "ollama" and deps.config.semantic_planner and isinstance(deps.library, HybridRetriever)
            and not state["turn"].explicit_web and not state["public_context"] and not state["metric"]
            and not requested_public_research(q)[0] and business.eligible(q,state["ledger"])):
        return "financial_facts"
    return "calculate"


async def business_goal(state: ChatState, runtime: Runtime[Services]):
    from .ledger import replacement_roles
    from .reasoning import Binding, IntentPlan, Request
    from .planner import BREAK_EVEN_REQUEST
    from .facts import canonical
    project, facts = state["ledger"].current, state["facts"]
    text = canonical(state["turn"].question)
    from .accounting import pending_role
    if (len(facts)==1 and facts[0].role=="money" and not (facts[0].left or facts[0].right.strip(".،"))
            and (role:=pending_role(project))):
        return {"goal": IntentPlan(scope="current",project="",mode="reported",
                   goals=[Request(kind=project.pending_kind,quote="")],
                   bindings=[Binding(ref=facts[0].span_id,role=role,base="")])}
    if project.entries and facts and any(f.fact_status=="superseded" for f in facts):
        try:
            selected = state["ledger"].mentioned(text) or project
            roles = replacement_roles(selected,facts)
        except ValueError:
            return {"answer":business.problem("ambiguous_update",bool(re.search("[ء-ي]",text)))}
        if len(roles)==len(facts) and selected.results and selected.results[-1].receipt:
            import json
            last=json.loads(selected.results[-1].receipt)["kind"]
            kind="break_even" if BREAK_EVEN_REQUEST.search(text) or last=="break_even" else "net"
            return {"goal":IntentPlan(scope="current",project=selected.name,mode="correction",
                    goals=[Request(kind=kind,quote="")],
                    bindings=[Binding(ref=k,role=v,base="") for k,v in roles.items()])}
    from .relations import local_plan
    from .financial_program import InvalidProgram

    question = state["turn"].question
    if (len(facts) >= 3 and business.numeric_request(question)
            and not re.search(r"نصيح|تنصح|اشرح|ازاي|كيف|مخاطر|\b(?:advice|risk|recommend|explain|why|should)\b",text)
            and not any(f.fact_status == "superseded" for f in facts)
            and not re.search(r"تصحيح|\bبدل\b|instead of|correction|احفظ|remember|سجل عندك",text)):
        try:
            return {"goal": local_plan(question, facts)}
        except InvalidProgram as exc:
            return {"answer":business.problem(str(exc),bool(re.search("[ء-ي]",text)))}
    goal = await interpret(runtime.context.planner, state["turn"].question, state["facts"],
                           list(state["ledger"].current.active))
    return {"goal": goal}


async def financial_facts(state: ChatState, runtime: Runtime[Services]):
    return {"facts": extract_facts(state["turn"].question)}


async def business_analysis(state: ChatState, runtime: Runtime[Services]):
    return await business.analyze(runtime.context.planner, state["turn"].question, state["goal"],
                                  state["facts"], state["ledger"], runtime.context.library, state["country"])


async def lot_result(state: ChatState, runtime: Runtime[Services]):
    try:
        return {"answer": await compute_lot(runtime.context.planner, state["turn"].question)}
    except GenerationProblem as exc:
        return {"error": exc.code}


async def calculate(state: ChatState, runtime: Runtime[Services]):
    deps = runtime.context
    config = deps.config
    turn = state["turn"]
    explicit_web = turn.explicit_web
    arabic = state["arabic"]
    raw_question = state["raw_question"]
    public_context = state["public_context"]
    calculation_history = state["calculation_history"]
    query = state["query"]
    country = state["country"]
    cutoff = state["cutoff"]
    calculation = None
    calculation_operation = ""
    receipt, unified_research = {}, None
    facet = "general"
    plan = None
    evidence_request = ""
    calculation_input = turn.calculation_input or raw_question
    if turn.calculation_input:
        calculation_history = [raw_question]
    cash_fallback = None if explicit_web else cash_plan(raw_question, calculation_history)
    wants_public_research, practical_request = requested_public_research(calculation_input)
    isolated_topic = public_research_query(wants_public_research)
    factual_request = wants_public_research if practical_request and isolated_topic else ""
    pilot = ""
    if config.semantic_planner and not public_context and not explicit_web and not cutoff and not book_list_request(query):
        # A contextual budget alone cannot supply the operands of a transaction.
        method_only = (config.provider == "ollama" and isinstance(deps.library, HybridRetriever)
                       and not wants_public_research and not calculation_history
                       and METHOD_REQUEST.search(calculation_input)
                       and len(collect_amounts(calculation_input, [])) <= 1
                       and not re.search(r"\b(?:كام|كم|how much|how many|سعر|نسبه|نسبة)\b", calculation_input, re.I))
        # Numeric planning consumes a call. Reserve it for actual figures, follow-ups,
        # or requests explicitly asking for a result with missing inputs.
        goal = state.get("goal")
        if goal and all(g.kind in {"advice","method"} for g in goal.goals):
            method_only = True
        need_math = bool(calculation_history or collect_amounts(calculation_input, [])
                         or re.search(r"\b(?:كام|كم|احسب|احسبلي|calculate|how much|how many|how long)\b",
                                      reference_text(calculation_input), re.I))
        scenario = None if method_only or not need_math else await calculate_scenarios(deps.planner, calculation_input)
        if scenario:
            calculation = (scenario.text, scenario.followup)
            calculation_operation = scenario.operation
            public_context = public_context or public_context_lookup(
                calculation_input, country, independent_analysis=True
            )
            if not (wants_public_research or public_context):
                return {"answer": calculated(*calculation, calculation_operation)}
        elif not method_only and need_math:
            if config.provider=="ollama" and isinstance(deps.library, HybridRetriever) and collect_amounts(calculation_input,[]):
                plan,amounts,evidence_request,unified_research=await unified_plan(
                    deps.planner,calculation_input,calculation_history)
                if plan is None:
                    prompt = "حدّد المطلوب والمبالغ ووحدة كل رقم." if arabic else "Confirm the calculation and units of each amount."
                    return {"answer": reply(insufficient(prompt), [], "clarification")}
            else:
                plan, amounts, evidence_request = await route_turn(
                    deps.planner, calculation_input, calculation_history
                )
            if plan:
                facet = plan.facet
                if plan.operation != "none" and plan.intent in {"calculate", "mixed"}:
                    calculation_operation = plan.operation
                    if cash_fallback and plan.operation in {
                        "fund_expansion",
                        "saving",
                        "save_time",
                        "surplus",
                    }:
                        calculation_operation = "fund_expansion"
                        calculation = cash_fallback
                    else:
                        arithmetic_question = (
                            calculation_input.rsplit(evidence_request, 1)[0]
                            if evidence_request
                            else calculation_input
                        )
                        calculation = execute(plan, amounts, arithmetic_question,receipt=receipt)
                    if plan.intent == "calculate" and not wants_public_research:
                        result = calculated(*calculation, calculation_operation)
                        if receipt:
                            result["calculation"]=receipt
                        if not calculation[0] and calculation[1]:
                            result["route"]="clarification"
                        return {"answer":result}
    if receipt.get("validation") == "validated" and receipt.get("formula") and calculation and calculation[0] and not calculation[1]:
        runtime.stream_writer({"type": "verified_calculation", "text": calculation[0]})
    if not evidence_request and wants_public_research:
        evidence_request = wants_public_research
    if not calculation and re.search(
        r"النظام الضريبي المبسط|النظام المبسط|الايصال الالكتروني|simplified tax|electronic receipt",
        reference_text(turn.question), re.I,
    ):
        facet = "tax"
    if (
        not calculation
        and cash_fallback
        and (not plan or plan.intent == "calculate" or not any(ch.isdigit() for ch in raw_question))
    ):
        answer = calculated(*cash_fallback, "fund_expansion")
        if not config.semantic_planner:
            answer["route"] = "cash_plan"
        return {"answer": answer}
    if practical_request:
        pilot = await propose_pilot(deps.planner, calculation_input, practical_request, arabic)

    return dict(
        calculation=calculation,
        calculation_operation=calculation_operation,
        receipt=receipt, unified_research=unified_research,
        facet=facet,
        plan=plan,
        evidence_request=evidence_request,
        wants_public_research=wants_public_research,
        isolated_topic=isolated_topic,
        practical_request=practical_request,
        factual_request=factual_request,
        public_context=public_context,
        pilot=pilot,
        calculation_history=calculation_history,
    )


async def direct_evidence(state: ChatState, runtime: Runtime[Services]):
    library = runtime.context.library
    question, explicit_web = state["turn"].question, state["turn"].explicit_web
    public_context = state["public_context"]
    cutoff = state["cutoff"]
    query = state["query"]
    country = state["country"]
    arabic = state["arabic"]
    metric = state["metric"]
    if public_context:
        return candidate(insufficient(""), [], "retrieval")
    if cutoff and (record := library.by_id.get(EGYPT_CPI_ID)):
        if not explicit_web:
            runtime.stream_writer("knowledge_base")
        text = record["finding_ar"] if arabic else record["text"].split("\n")[-2]
        if arabic:
            text = f"{record['title']}. {text}"
        note = (
            f"دي قراءة منشورة عن الشهر السابق. لحد {cutoff.isoformat()} الشهر الجاري لسه ما اكتملش."
            if arabic
            else f"The current month had not ended as of {cutoff.isoformat()}."
        )
        draft = Draft(status="partial", blocks=[AnswerBlock(text=text, citations=[1])], limitations=note)
        return candidate(draft, [record], "dated_indicator")
    if explicit_web:
        return candidate(insufficient(""), [], "retrieval")
    if not state["calculation"] and not state["wants_public_research"] and isinstance(library, HybridRetriever):
        if summary := study_summary(question, library, arabic):
            runtime.stream_writer("knowledge_base")
            return {"answer": complete_answer(state, *summary, "evidence_card")}
    if economics := school_economics(query, country, library, arabic):
        runtime.stream_writer("knowledge_base")
        draft, records = economics
        return {"answer": complete_answer(state, draft, records, "school_economics")}
    if recent := library.by_id.get(recent_egypt_source(query, country)):
        runtime.stream_writer("knowledge_base")
        answer = Draft(
            status="answered",
            blocks=[AnswerBlock(text=recent["finding_ar"], citations=[1])],
            limitations=recent["limit_ar"],
        )
        return {"answer": complete_answer(state, answer, [recent], "dated_indicator")}
    if metric is None:
        metric = await run_in_threadpool(
            indicator_match, library.database, query, country, current_turn=question
        )
    if metric:
        runtime.stream_writer("knowledge_base")
        if metric.records:
            records = list(metric.records)
            answer = observation_answer(records, [metric.message] if metric.message else [], arabic)
            return {"answer": complete_answer(state, answer, records, "historical_indicator")}
        related = [library.by_id[metric.reference]] if metric.reference in library.by_id else []
        return candidate(insufficient(metric.message), [], "indicator_unavailable", related)
    return {}


async def research_plan(state: ChatState, runtime: Runtime[Services]):
    deps = runtime.context
    config, library = deps.config, deps.library
    question = state["turn"].question
    factual_request = state["factual_request"]
    evidence_request = state["evidence_request"]
    query = state["query"]
    calculation = state["calculation"]
    isolated_topic = state["isolated_topic"]
    previous = state["previous"]
    research = state.get("unified_research")
    wants_public_research = state["wants_public_research"]
    country = state["country"]
    arabic = state["arabic"]
    evidence_query = factual_request or evidence_request or query
    if config.semantic_planner and (calculation is None or evidence_request) and not book_list_request(query):
        research_focus = isolated_topic or (evidence_query if evidence_request else question)
        if (config.provider == "ollama" and not wants_public_research and not factual_request
                and isinstance(library, HybridRetriever)):
            runtime.stream_writer("knowledge_base")
            selected = await select_method(
                deps.planner, library, research_focus, state["facet"], country, arabic, context=question
            )
            if selected:
                draft, records = selected
                topics = {tag[7:] for row in records for tag in row["terms"] if tag.startswith("retail:")}
                facet = next(iter(topics)) if len(topics) == 1 else state["facet"]
                return {"answer": complete_answer({**state, "facet": facet}, draft, records, "evidence_card")}
            # Explicit brainstorming needs no external evidence. Preserve the evidence path
            # for factual tasks, calculations and ambiguous mixed requests.
            if re.search(r"محتار|تنصح|اقترح|أعمل إيه|اعمل ايه|بفكر|suggest|brainstorm|ideas? for|advice", question, re.I):
                if advice := await local_guidance({**state, "research": research}, deps):
                    return {"answer": advice}
        # Leave two calls available for generation and claim review.
        if not research and (remaining_calls() is None or remaining_calls() >= 3):
            research = await plan_research(deps.planner, research_focus, [] if evidence_request else previous)
        if research and research.clarification and calculation is None and not wants_public_research:
            return {
                "answer": complete_answer(state, insufficient(research.clarification), [], "clarification")
            }
    lookup = bool(factual_request or research and research.deliverable == "fact"
                  or (not research and config.semantic_planner and not METHOD_REQUEST.search(evidence_query)))
    runtime.stream_writer("knowledge_base")
    if research and research.deliverable == "assessment" and not wants_public_research:
        if brief := market_assessment(question, country, library, arabic):
            draft, records = brief
            return {"answer": complete_answer(state, draft, records, "market_assessment")}

    return dict(research=research, lookup=lookup, evidence_query=evidence_query)


async def retrieve(state: ChatState, runtime: Runtime[Services]):
    library = runtime.context.library
    question = state["turn"].question
    research = state["research"]
    plan = state["plan"]
    lookup = state["lookup"]
    facet = state["facet"]
    evidence_query = state["evidence_query"]
    country = state["country"]
    query = state["query"]
    evidence_request = state["evidence_request"]
    arabic = state["arabic"]
    search_terms = research.search_terms if research else ""
    if (
        plan
        and not lookup
        and facet != "tax"
        and (facet != "general" or not search_terms)
        and isinstance(library, HybridRetriever)
    ):
        facet = await run_in_threadpool(library.check_facet, evidence_query, country, facet)
    if (search_terms or lookup) and isinstance(library, HybridRetriever):
        retrieved = await run_in_threadpool(
            library.search,
            evidence_query,
            country,
            facet=facet,
            search_terms=search_terms,
            use_decision_profile=not lookup,
        )
    elif facet == "general":
        retrieved = await run_in_threadpool(library.search, evidence_query, country)
    else:
        retrieved = await run_in_threadpool(library.search, evidence_query, country, facet=facet)

    if isinstance(library, HybridRetriever) and lookup and retrieved:
        retrieved = await run_in_threadpool(library.passages, evidence_query, retrieved)
    if not retrieved:
        return {"facet": facet, **candidate(insufficient(""), [], "retrieval")}
    if (not evidence_request and not state["wants_public_research"]
            and (reports := report_sources(question, retrieved, country, arabic))):
        return {"answer": complete_answer(state, *reports, "evidence_card")}
    if book_list_request(query):
        return {
            "answer": complete_answer(
                {**state, "facet": facet}, sourced_books(question, retrieved), retrieved, "book_lookup"
            )
        }
    if research and research.deliverable == "method" and not evidence_request:
        if direct := practical_fallback(
            retrieved, question, arabic, facet, method_only=True, direct_only=True
        ):
            return {"answer": complete_answer({**state, "facet": facet}, direct, retrieved, "evidence_card")}

    return {"retrieved": retrieved, "facet": facet}


async def generate(state: ChatState, runtime: Runtime[Services]):
    deps = runtime.context
    question = state["turn"].question
    facet = state["facet"]
    research = state["research"]
    evidence_request = state["evidence_request"]
    calculation = state["calculation"]
    factual_request = state["factual_request"]
    previous = state["previous"]
    retrieved = state["retrieved"]
    try:
        generated_context = {"facet": facet}
        if research and not evidence_request:
            generated_context["requested_deliverable"] = research.request
            generated_context["evidence_mode"] = {
                "fact": "look_up",
                "method": "method",
                "assessment": "assessment",
            }.get(research.deliverable, "explain")
        if calculation:
            generated_context["calculation_already_displayed"] = calculation[0]
        if evidence_request:
            generated_context["evidence_request"] = evidence_request
        if factual_request:
            generated_context.update(evidence_mode="source_brief", evidence_request=factual_request)
        draft = await deps.generator.respond(
            factual_request or evidence_request or question, previous, retrieved, context=generated_context
        )
    except GenerationProblem as exc:
        return {"generation_error": exc.code}
    return {"draft": draft}


async def verify_local(state: ChatState, runtime: Runtime[Services]):
    deps = runtime.context
    config = deps.config
    question = state["turn"].question
    query = state["query"]
    facet = state["facet"]
    lookup = state["lookup"]
    retrieved = state["retrieved"]
    research = state["research"]
    previous = state["previous"]
    country = state["country"]
    factual_request = state["factual_request"]
    calculation = state["calculation"]
    route = decision_route(query) if facet == "general" and not lookup else None
    brief_route = f"food_{route}" if route in {"branch", "profit"} else route
    if code := state.get("generation_error"):
        if brief := decision_brief(route, question, retrieved):
            return {"answer": complete_answer(state, brief, retrieved, brief_route)}
        if book_query(query):
            brief = sourced_books(question, retrieved)
            brief.status = "partial"
            return {"answer": complete_answer(state, brief, retrieved, "book_lookup")}
        if code == "model_budget":
            if advice := await local_guidance(state, deps):
                return {"answer": advice}
            return {"answer": complete_answer(state, insufficient(
                "محتاج سؤال أضيق عشان أقدر أتحقق من الإجابة." if state["arabic"] else
                "Please narrow the request so I can verify the answer."
            ), [], "retrieval")}
        if config.provider == "ollama" and code in {"incomplete_generation", "invalid_grounding"}:
            return {}
        if calculation:
            return {"answer": complete_answer(state, insufficient(""), [], "retrieval")}
        return {"error": code}
    draft = state["draft"]
    arabic = state["arabic"]
    draft = guard_draft(draft, retrieved, factual_request or query, country, arabic)
    if (research or config.semantic_planner) and draft.blocks:
        draft = await review_grounding(
            deps.planner,
            draft,
            retrieved,
            factual_request or state["evidence_request"] or question,
            factual_request or (research.request if research else state["evidence_query"]),
            previous,
            country,
            lookup=lookup,
        )
    if deps.metrics and state["draft"].blocks:
        deps.metrics.counts["verification.local.blocks"]+=len(state["draft"].blocks)
        deps.metrics.counts["verification.local.removed"]+=len(state["draft"].blocks)-len(draft.blocks)
    if brief := decision_brief(route, question, retrieved, draft):
        return {"answer": complete_answer(state, brief, retrieved, brief_route)}
    if draft.status == "insufficient":
        return {}
    return candidate(draft, retrieved, "retrieval")


async def evidence_fallback(state: ChatState, runtime: Runtime[Services]):
    """Only try a local evidence card after an unsupported or malformed response."""
    deps = runtime.context
    lookup = state["lookup"]
    wants_public_research = state["wants_public_research"]
    retrieved = state["retrieved"]
    research = state["research"]
    previous = state["previous"]
    evidence_query = state["evidence_query"]
    arabic = state["arabic"]
    facet = state["facet"]
    country = state["country"]
    search_terms = research.search_terms if research else ""
    fallback_query = f"{evidence_query}\n{search_terms}" if search_terms else evidence_query
    if not (lookup or wants_public_research):
        fallback = practical_fallback(
            retrieved,
            fallback_query,
            arabic,
            facet,
            method_only=bool(research and research.deliverable == "method"),
        )
        if fallback and (research or deps.config.semantic_planner):
            fallback = await review_grounding(
                deps.planner, fallback, retrieved, evidence_query, research.request if research else evidence_query, previous, country, lookup=False
            )
        if fallback and fallback.blocks:
            return {"answer": complete_answer(state, fallback, retrieved, "evidence_card")}
    return candidate(insufficient(""), [], "retrieval")


def measured(step):
    @wraps(step)
    async def run(state, runtime):
        start = monotonic()
        try:
            return await step(state, runtime)
        except Exception as exc:
            import logging
            logging.getLogger(__name__).error("node=%s type=%s", step.__name__, type(exc).__name__)
            raise
        finally:
            if runtime.context.metrics:
                runtime.context.metrics.timing(step.__name__, monotonic() - start)

    return run


def build_graph():
    graph = StateGraph(ChatState, context_schema=Services, input_schema=TurnInput, output_schema=TurnOutput)
    for step in (
        resolve,
        public_table,
        read_observation,
        observations,
        lot_result,
        business_goal,
        financial_facts,
        business_analysis,
        calculate,
        direct_evidence,
        research_plan,
        retrieve,
        generate,
        verify_local,
        evidence_fallback,
        approve_search,
        search_public,
        verify_web,
        finish_web,
    ):
        graph.add_node(measured(step))

    def advance(source, target, *, can_offer_web=False):
        def route(state: ChatState):
            if "answer" in state or "error" in state:
                return END
            if can_offer_web and "candidate" in state:
                return "approve_search"
            return target

        paths = [END, target]
        if can_offer_web:
            paths.append("approve_search")
        graph.add_conditional_edges(source, route, paths)

    graph.add_edge(START, "resolve")
    graph.add_conditional_edges("resolve", route_observations, [END, "read_observation", "observations","public_table"])
    graph.add_edge("public_table", END)
    graph.add_edge("read_observation", "observations")
    graph.add_conditional_edges("observations", calculation_route, [END, "calculate", "lot_result", "financial_facts"])
    advance("financial_facts", "business_goal")
    advance("business_goal", "business_analysis")
    advance("business_analysis", "calculate")
    graph.add_edge("lot_result", END)
    advance("calculate", "direct_evidence")
    advance("direct_evidence", "research_plan", can_offer_web=True)
    advance("research_plan", "retrieve")
    advance("retrieve", "generate", can_offer_web=True)
    graph.add_edge("generate", "verify_local")
    advance("verify_local", "evidence_fallback", can_offer_web=True)
    advance("evidence_fallback", "approve_search")
    advance("approve_search", "search_public")
    advance("search_public", "verify_web")
    graph.add_conditional_edges("verify_web", after_verification, ["search_public", "finish_web"])
    graph.add_edge("finish_web", END)
    return graph.compile(name="FinChat")


CHAT_GRAPH = build_graph()


async def run_turn(
    services: Services,
    question: str,
    market: str,
    history: list[str],
    pending: str,
    report_search: Callable[[str | dict], None],
    *, nodes: list[str] | None = None, ledger: Ledger = Ledger(),
) -> TurnOutput:
    inputs = TurnInput(raw_question=question, market=market, history=history, pending=pending,ledger=ledger)
    config = RunnableConfig(recursion_limit=20, callbacks=[])
    # Never export questions or retrieved evidence, even when tracing is enabled globally.
    result = None
    with inference_budget() as budget, tracing_context(enabled=False, parent=False):
        async for kind, data in CHAT_GRAPH.astream(
            inputs,
            context=services,
            config=config,
            stream_mode=["custom", "values", "updates"],
            version="v1",
            output_keys=["turn", "answer", "error","updated"],
        ):
            if kind == "custom":
                report_search(data)
            elif kind == "updates":
                if nodes is not None:
                    nodes.extend(k for k in data if k in CHAT_GRAPH.nodes)
            elif "answer" in data or "error" in data:
                result = data
    if services.metrics:
        services.metrics.counts[f"inference_calls.{3-budget.remaining}"]+=1
    if result is None:
        raise RuntimeError("Chat graph ended without an answer or provider error")
    return result
