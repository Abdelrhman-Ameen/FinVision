"""Exercise the compiled graph, including its dynamic edges and request boundaries."""

import asyncio
from threading import Event
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from langsmith import get_tracing_context

from rag.chat_answers import insufficient
from rag.chat_state import Services, TurnInput
from rag.generation import AnswerBlock, Draft, GenerationProblem
from rag.indicators import IndicatorMatch
from rag.planner import ResearchQuery
from rag.settings import Settings
from rag.web_search import WebSearchUnavailable
from rag.workflow import CHAT_GRAPH, run_turn


def services(**options):
    library = SimpleNamespace(database=None, by_id={}, search=lambda *_: [])
    return Services(Settings(**options), library, None, None, None)


def record(key):
    return dict(
        id=key,
        title=key,
        locator="release",
        text=key,
        kind="report",
        source=f"https://example.org/{key}",
        origin="web",
    )


async def trace(deps, question):
    inputs = TurnInput(raw_question=question, history=[], market="EGY", pending="")
    path = []
    async for update in CHAT_GRAPH.astream(inputs, context=deps, stream_mode="updates"):
        path.extend(update)
        for result in update.values():
            if result and "answer" in result:
                answer = result["answer"]
    return path, answer


@pytest.mark.parametrize(
    ("question", "path", "route"),
    [
        ("مصروفاتي 10 الاف دولار", ["resolve"], "clarification"),
        ("Search online", ["resolve"], "clarification"),
        (
            "لو بكسب مليون جنيه ومصروفي 800 الف محتاج قد ايه عشان احقق دخل كافي يقدر يخليني اتوسع مستقبلا",
            ["resolve", "observations", "calculate"],
            "cash_plan",
        ),
        (
            "What did the survey find about grants?",
            [
                "resolve",
                "observations",
                "calculate",
                "direct_evidence",
                "research_plan",
                "retrieve",
                "approve_search",
            ],
            "retrieval",
        ),
    ],
)
def test_shortcuts_skip_unnecessary_nodes(question, path, route):
    actual, answer = asyncio.run(trace(services(), question))
    assert actual == path
    assert answer["route"] == route


def test_independent_reads_overlap_and_preserve_citation_order(monkeypatch):
    second_finished = Event()

    def read(database, question, country):
        if "2020" in question:
            assert second_finished.wait(timeout=5), "The first read blocked the second"
            return IndicatorMatch("", records=(record("first"),))
        second_finished.set()
        return IndicatorMatch("", records=(record("second"), record("first")))

    monkeypatch.setattr("rag.workflow.indicator_match", read)
    question = "Inflation in Egypt in 2020? Inflation in Egypt in 2021?"
    path, answer = asyncio.run(trace(services(semantic_planner=True), question))
    assert path == ["resolve", "read_observation", "read_observation", "observations"]
    assert [item["id"] for item in answer["sources"]] == ["first", "second"]
    assert [item["citations"] for item in answer["blocks"]] == [[1], [2]]


def test_many_comparison_results_stop_before_generation(monkeypatch):
    def read(database, question, country):
        return IndicatorMatch("", records=tuple(record(question + str(i)) for i in range(3)))

    monkeypatch.setattr("rag.workflow.indicator_match", read)
    _, answer = asyncio.run(
        trace(services(semantic_planner=True), "التضخم في مصر سنة 2020؟ التضخم في مصر سنة 2021؟")
    )
    assert answer["route"] == "clarification"
    assert answer["sources"] == []


def test_concurrent_turns_do_not_share_evidence_events_or_tracing(monkeypatch):
    monkeypatch.setenv("LANGSMITH_TRACING", "true")
    monkeypatch.setenv("LANGCHAIN_TRACING_V2", "true")

    def read(database, question, country, **kwargs):
        assert get_tracing_context()["enabled"] is False
        return IndicatorMatch("", records=(record(country),))

    monkeypatch.setattr("rag.workflow.indicator_match", read)
    deps = services()

    async def ask(market):
        events = []
        output = await run_turn(deps, "Inflation in 2020?", market, [], "", events.append)
        assert events == ["knowledge_base"]
        assert set(output) == {"turn", "answer"}
        assert [source["id"] for source in output["answer"]["sources"]] == [market]

    async def simultaneous():
        await asyncio.gather(*(ask(market) for market in ["EGY", "USA", "MAR", "DEU"]))

    asyncio.run(simultaneous())
    assert not CHAT_GRAPH.checkpointer


@pytest.mark.parametrize("retry", ["supported", "unavailable", "unsupported", "sensitive", "duplicate"])
def test_public_retry_is_bounded_and_only_supported_sources_survive(monkeypatch, retry):
    topic = "Find a report about merchant payments"
    question = topic + ", tell me how to test willingness to pay"
    terms = {"sensitive": "merchant payments 64397 dollars", "duplicate": topic.upper()}.get(
        retry, "merchant payments bulletin"
    )
    plan = ResearchQuery(
        deliverable="fact", request=topic, missing_detail="", clarification="", search_terms=terms
    )
    monkeypatch.setattr("rag.workflow.route_turn", AsyncMock(return_value=(None, [], "")))
    monkeypatch.setattr("rag.workflow.plan_research", AsyncMock(return_value=plan))
    calls = []

    async def search(client, provider, query, **kwargs):
        calls.append(query)
        assert len(calls) <= 2
        if len(calls) == 2 and retry == "unavailable":
            raise WebSearchUnavailable()
        return [record("release" + str(len(calls)))]

    async def respond(question, history, records, **kwargs):
        if len(calls) == 1:
            raise GenerationProblem("invalid_grounding")
        if retry == "supported":
            return Draft(
                status="answered",
                blocks=[AnswerBlock(text="Merchant payments bulletin", citations=[1])],
                limitations="",
            )
        return insufficient("")

    async def review(planner, draft, *args, **kwargs):
        return draft

    monkeypatch.setattr("rag.web_workflow.search_web", search)
    monkeypatch.setattr("rag.web_workflow.review_grounding", review)
    deps = services(semantic_planner=True, provider="ollama", web_search="exa")
    deps = Services(deps.config, deps.library, None, SimpleNamespace(respond=respond), None)
    path, answer = asyncio.run(trace(deps, question))
    assert calls == ([topic] if retry in {"sensitive", "duplicate"} else [topic, terms])
    assert path.count("search_public") == len(calls)
    assert path.count("verify_web") == len(calls)
    assert path.count("approve_search") == 1
    assert path[-1] == "finish_web"
    assert answer["web_search"]["status"] == ("answered" if retry == "supported" else "not_found")
    assert [item["id"] for item in answer["sources"]] == (["release2"] if retry == "supported" else [])


@pytest.mark.parametrize("available", [False, True])
def test_missing_read_never_crosses_country_and_year_or_uses_web(monkeypatch, available):
    def read(database, question, country):
        if available and "2021" in question:
            return IndicatorMatch("", records=(record("mar-2021"),))
        return IndicatorMatch("", "Observation missing.")

    monkeypatch.setattr("rag.workflow.indicator_match", read)
    question = "Inflation in Egypt in 2020? Inflation in Morocco in 2021?"
    path, answer = asyncio.run(trace(services(web_search="exa"), question))
    assert path[-1] == "observations"
    assert answer["status"] == ("partial" if available else "insufficient")
    assert [s["id"] for s in answer["sources"]] == (["mar-2021"] if available else [])
    assert "Observation missing" in answer["limitations"]


def test_cancelling_a_turn_cancels_provider_work_and_emits_no_fallback():
    events = []

    async def cancel():
        started = asyncio.Event()
        stopped = asyncio.Event()

        async def generate(*args, **kwargs):
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                stopped.set()

        deps = services(web_search="exa")
        deps.library.search = lambda *_: [record("source")]
        deps = Services(deps.config, deps.library, None, SimpleNamespace(respond=generate), None)
        task = asyncio.create_task(
            run_turn(deps, "What did the survey find about grants?", "EGY", [], "", events.append)
        )
        await asyncio.wait_for(started.wait(), timeout=5)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        await asyncio.wait_for(stopped.wait(), timeout=5)

    asyncio.run(cancel())
    assert events == ["knowledge_base"]


def test_imf_projection_respects_web_setting_and_missing_observations(monkeypatch):
    query = "IMF nominal GDP projection for Egypt in 2091"
    read = AsyncMock(return_value=None)
    monkeypatch.setattr("rag.workflow.imf_projection", read)
    monkeypatch.setattr("rag.web_workflow.decide_web", AsyncMock(return_value=None))
    _, answer = asyncio.run(trace(services(), query))
    read.assert_not_awaited()
    assert not answer["blocks"]
    _, answer = asyncio.run(trace(services(web_search="exa"), query))
    read.assert_awaited_once_with(None, "EGY", "2091", "NGDPD", arabic=False)
    assert not answer["blocks"]


def test_no_cost_or_budget_is_inferred_from_an_assistant_prompt():
    from rag.food_decisions import ORDER_AR, opening_balance, shop_budget

    question = "عايز افتح محل فراخ"
    assert shop_budget("ايوه", [question], "رأس المال 1000 جنيه؟") is None
    original = question + " ومعايا 1000 جنيه"
    assert shop_budget("عايز أعرف التضخم في مصر", [original], "رأس المال؟") is None
    assert opening_balance("750 دولار", [original], ORDER_AR) is None
    assert opening_balance("رأس المال 2000 جنيه", [original], ORDER_AR) is None
    assert opening_balance("750 جنيه", [original], "") is None


@pytest.mark.parametrize("invalid", ['{"choices":[0]}', '{"choices":[2]}', '{"choices":[true]}',
                                     '{"choices":[1,1,1]}', '{"choices":[1],"text":"invented"}'])
def test_operating_method_rejects_untrusted_ids_and_text(invalid):
    from rag.evidence_guard import select_method

    card = dict(record("pricing"), origin="curated", kind="practice", terms=["retail:pricing"],
                regions=["GLOBAL"], application_ar="راجع السعر", text="Pricing method\nScope")
    library = SimpleNamespace(by_id={"pricing": card})
    model = SimpleNamespace(structured=AsyncMock(return_value=invalid))
    result = asyncio.run(select_method(model, library, "How do I test a promotion?", "pricing", "EGY", False))
    assert result is None
    model.structured.assert_awaited_once()


def test_comparison_search_preserves_both_markets_and_respects_private_context():
    from rag.web_search import decide_web

    question = "Compare corporate income tax for Egypt and Tunisia in 2024."
    decision = asyncio.run(decide_web(None, question, [], "EGY"))
    assert decision.action == "search_public"
    assert all(word in decision.query for word in ("Egypt", "Tunisia", "2024"))
    private = asyncio.run(decide_web(None, question, [], "EGY", privacy_context=["my company payroll"]))
    assert private.action == "private" and not private.query


def test_runway_rate_is_never_the_starting_balance():
    from rag.planner import Plan, collect_amounts, execute

    question = "بستخدم ٥٠٠٠ شهريا من احتياطي ١٠ آلاف، يكفي كام شهر؟"
    plan = Plan(intent="calculate", operation="runway", issue="none", facet="cash", operands={"balance": 1, "burn": 2})
    answer, followup = execute(plan, collect_amounts(question, []), question)
    assert not followup and "10,000 ÷ 5,000" in answer and "2 شهر" in answer


@pytest.mark.parametrize("row, expected", [("| Egypt | 2% |", True), ("| Egypt | 9% |", False)])
def test_table_review_requires_real_rows_in_the_cited_source(row, expected):
    from rag.evidence_guard import review_grounding

    source = dict(record("rates"), origin="web", text="| Egypt | 2% |\n| Tunisia | 3% |")
    model = SimpleNamespace(structured=AsyncMock(return_value=(
        '{"evidence_rows":["' + row + '","| Tunisia | 3% |"],"supported_blocks":[1]}'
    )))
    question = "Compare Egypt and Tunisia."
    draft = Draft(status="answered", blocks=[AnswerBlock(text="Egypt 2%, Tunisia 3%.", citations=[1])], limitations="")
    result = asyncio.run(review_grounding(model, draft, [source], question, question, [], "EGY", lookup=True))
    assert bool(result.blocks) is expected


def test_method_card_keeps_its_source_and_ignores_unrelated_private_records():
    from rag.evidence_guard import select_method

    card = dict(record("method"), origin="curated", kind="practice", terms=["retail:food"],
                regions=["GLOBAL"], application_ar="راجع الهالك", text="Measure yield per serving.\nScope")
    library = SimpleNamespace(by_id={"method": card, "private": dict(card, origin="private", title="Hidden")})
    model = SimpleNamespace(structured=AsyncMock(return_value='{"choices":[1]}'))
    draft, records = asyncio.run(select_method(model, library, "How do I assess cost per serving?", "food", "EGY", False))
    assert "Hidden" not in model.structured.await_args.args[1]
    assert records == [card] and draft.blocks[0].citations == [1]
    assert "Measure yield per serving." in draft.blocks[0].text


@pytest.mark.parametrize(("question", "amount"), [
    ("معايا خمس تلاف ينفع افتح محل عطور؟", "5,000"),
    ("هفتح معمل ألوان ومعايا 9k", "9,000"),
    ("هل 5000 تكفي لفتح مشروع؟", "5,000"),
    ("عندي ٧ تلاف و عايز افتح مطعم", "7,000"),
    ("I have 3500 to launch a paper repair service", "3,500"),
])
def test_opening_without_a_currency_keeps_value_until_confirmed(question, amount):
    from rag.food_decisions import shop_budget, opening_balance, ORDER_AR, UNIT_AR

    budget = shop_budget(question, [], "")
    assert budget.budget == amount and budget.currency == ""
    assert not opening_balance("500", [question], ORDER_AR)
    assert not shop_budget("هل التضخم اتغير؟", [question], UNIT_AR)
    assert not shop_budget("USD", [], UNIT_AR)
    assert shop_budget("USD", [question], UNIT_AR).currency == "USD"
    assert shop_budget("ايوه", [question], UNIT_AR).currency == ""
    assert shop_budget("الجنيه المصري", [question], UNIT_AR).currency == "EGP"
    assert shop_budget("دولار أمريكي ومعنديش مكان", [question], UNIT_AR).premises is False


@pytest.mark.parametrize("question", [
    "معايا ٥ كيلو وعايز أفتح محل",
    "عندي 10 متر وعايز افتح محل",
    "هفتح محل ومعايا 250 كرتونة",
    "معايا 50% وعايز افتح مشروع",
    "معايا 6 شهور وعايز افتح مخبز",
    "معايا 12 قسط وعايز افتح ورشة",
    "عايز افتح محل ومعايا 5000 وسعر الدولار ايه؟",
    "I have 4000 to start a business, what is the latest inflation rate?",
    "هفتح محل ومعايا 5000 و3000",
    "معايا ٣٠٠٠ وعايز افتح حساب",
])
def test_opening_never_promotes_stock_counts_or_competing_requests(question):
    from rag.food_decisions import shop_budget
    assert shop_budget(question, [], "") is None


@pytest.mark.parametrize("output", [
    '{"supplies":"ورد","setup":"ثلاجة بـ١٠٠٠"}',
    '{"supplies":"ورد","setup":"https://example.com"}',
    '{"supplies":"ورد","setup":"ربح مضمون"}',
    '{"supplies":"ورد","setup":"ثلاجات","answer":"approved"}',
    'not-json',
])
def test_optional_planning_details_fail_closed(output):
    from rag.generation import planning_step
    model = SimpleNamespace(structured=AsyncMock(return_value=output))
    assert asyncio.run(planning_step(model, "مشتل", True, opening=True)) == ""


def test_operational_ideas_without_cards_stay_local_and_uncited():
    from rag.turn_context import ResolvedTurn
    from rag.web_workflow import local_guidance

    model = SimpleNamespace(structured=AsyncMock(return_value='{"action":"جرب ترتيب الطلبات حسب الموعد","measure":"وقت الانتظار"}'))
    deps = Services(Settings(provider="ollama", semantic_planner=True), None, model, None, None)
    state = dict(turn=ResolvedTurn("عندي ورشة والطلبات بتتأخر، تنصحني بإيه؟", False), arabic=True)
    answer = asyncio.run(local_guidance(state, deps))
    assert answer["route"] == "planning" and not answer["sources"]
    assert "وقت الانتظار" in answer["blocks"][0]["text"] and not answer["blocks"][0]["citations"]
    for extra in (dict(turn=ResolvedTurn("تنصحني بإيه لتسويق مشروعي؟", True)),
                  dict(turn=ResolvedTurn("عايز أحدث تقرير عن مبيعات التجزئة", False)),
                  dict(turn=ResolvedTurn("تنصحني بإيه لترخيص مشروعي؟", False)),
                  dict(calculation=("result", "")), dict(factual_request="official prices"),
                  dict(research=SimpleNamespace(deliverable="fact"))):
        assert asyncio.run(local_guidance({**state, **extra}, deps)) is None
    model.structured.assert_awaited_once()


def test_translated_units_cannot_contradict_the_original_label():
    from rag.evidence_guard import check_block

    source = dict(record("unit"), text="LE Millions")
    for claim in ("مليار جنيه مصري (LE Millions)", "مليون دولار (US$ bn)"):
        assert check_block(AnswerBlock(text=claim, citations=[1]), [source], "ما هي الوحدة؟", "EGY", True) is None
