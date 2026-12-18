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
