import json
from contextlib import closing

import httpx
import pytest
from fastapi.testclient import TestClient

from rag.data_tools.rag_library import build_index, connect_readonly, rank
from rag.app import CHAT_EVENTS, create_app, frontend_page
from rag.book_search import book_query
from rag.food_decisions import decision_route, food_route, search_profile
from rag.evidence_guard import check_block, market_assessment
from rag.generation import AnswerBlock, Ollama
from rag.settings import Settings


@pytest.fixture(scope="module")
def database(tmp_path_factory):
    file = tmp_path_factory.mktemp("rag-chat") / "source.sqlite"
    build_index(file)
    return file


class TestLibrary:
    __test__ = False

    def __init__(self, database, empty=False):
        self.database = database
        self.queries = []
        with closing(connect_readonly(database)) as db:
            self.by_id = {
                identifier: json.loads(payload) for identifier, payload in db.execute(
                    "SELECT id, payload FROM evidence WHERE id IN (?, ?)",
                    ("eg-microfinance-rct", "eg-cbe-exchange"),
                )
            }
        self.records = [] if empty else [self.by_id["eg-microfinance-rct"]]

    def search(self, question, country):
        self.queries.append((question, country))
        return self.records


def candidate(text="في تجربة مصرية، اتقارن القرض بالمنحة.", citations=(1,), status="answered"):
    return {
        "candidates": [{
            "finishReason": "STOP",
            "content": {"parts": [{"text": json.dumps({
                "status": status,
                "blocks": [{"text": text, "citations": list(citations)}] if status != "insufficient" else [],
                "limitations": "التجربة تخص المشاركين فيها." if status != "insufficient" else "المصادر غير كافية.",
            })}]},
        }],
    }


def chat_client(database, handler, key="unit-test-key", empty=False):
    library = TestLibrary(database, empty=empty)
    application = create_app(settings=Settings(api_key=key), retriever=library, transport=httpx.MockTransport(handler))
    return TestClient(application, base_url="http://localhost"), library


def test_cpu_sum_under_model_pressure_and_local_window(database):
    from time import monotonic
    from unittest.mock import Mock
    client, _ = chat_client(database, lambda *_: pytest.fail("CPU path should not call the model"))
    with client:
        client.app.state.capacity = Mock(locked=lambda: True)
        request = {"question": "٨ + ١٧", "session": ""}
        response = client.post("/api/chat", json=request)
        assert response.json()["calculation"]["value"] == "25"
        assert client.post("/api/chat", json={"question": "Explain my next sales plan"}).status_code == 429
        client.app.state.chat_window.extend([monotonic()] * 120)
        busy = client.post("/api/chat", json=request)
        assert busy.status_code == 429 and int(busy.headers["retry-after"]) > 0


def test_end_to_end_chat_has_numbered_trusted_sources_and_no_key_in_content(database):
    sent = []

    def provider(request):
        sent.append(request)
        assert request.headers["x-goog-api-key"] == "unit-test-key"
        assert request.url.host == "generativelanguage.googleapis.com"
        outbound = json.loads(request.content)
        assert "unit-test-key" not in json.dumps(outbound)
        evidence = json.loads(outbound["contents"][0]["parts"][0]["text"])["evidence"]
        assert evidence[0]["number"] == 1
        assert "مصر" in evidence[0]["excerpt"]
        assert "tools" not in outbound
        return httpx.Response(200, json=candidate())

    client, library = chat_client(database, provider)
    with client:
        page = client.get("/")
        assert page.status_code == 200
        assert "FinChat" in page.text
        assert client.get("/assets/chat.js").status_code == 200
        status = client.get("/api/status")
        assert status.json()["api_configured"] is True
        assert "unit-test-key" not in status.text
        result = client.post("/api/chat", json={"question": "فيه دراسة عن القروض والمنح في مصر؟"})
        assert result.status_code == 200
        assert result.headers["cache-control"] == "no-store"
    body = result.json()
    assert body["route"] == "retrieval"
    assert body["blocks"][0]["citations"] == [1]
    assert body["sources"][0]["id"] == "eg-microfinance-rct"
    assert body["sources"][0]["url"].startswith("https://www.povertyactionlab.org/")
    assert len(library.queries) == len(sent) == 1


@pytest.mark.parametrize("numbers", [(2,), (0,), ()])
def test_bad_or_missing_citations_never_reach_chat(database, numbers):
    client, _ = chat_client(database, lambda _: httpx.Response(200, json=candidate(citations=numbers)))
    with client:
        response = client.post("/api/chat", json={"question": "إيه أثر التمويل؟"})
    assert response.status_code == 502
    assert response.json()["error"]["code"] in {"invalid_grounding", "incomplete_generation"}
    assert "blocks" not in response.json()


def test_empty_retrieval_does_not_spend_gemini_quota(database):
    client, _ = chat_client(database, lambda _: pytest.fail("Unexpected Gemini call"), empty=True)
    with client:
        result = client.post("/api/chat", json={"question": "سؤال خارج التغطية"}).json()
    assert result["status"] == "insufficient"
    assert result["sources"] == result["blocks"] == []


def test_model_can_abstain_and_does_not_show_unrelated_citations(database):
    client, _ = chat_client(database, lambda _: httpx.Response(200, json=candidate(status="insufficient")))
    with client:
        result = client.post("/api/chat", json={"question": "نامت إمتى القطط النهاردة؟"}).json()
    assert result["status"] == "insufficient"
    assert result["sources"] == result["blocks"] == []


def test_empty_partial_is_reported_as_insufficient_evidence(database):
    reply = candidate(status="insufficient")
    part = reply["candidates"][0]["content"]["parts"][0]
    part["text"] = json.dumps({**json.loads(part["text"]), "status": "partial"})
    client, _ = chat_client(database, lambda _: httpx.Response(200, json=reply))
    with client:
        response = client.post("/api/chat", json={"question": "فيه بيانات مقارنة للسوق؟"})
    assert response.status_code == 200
    answer = response.json()
    assert answer["status"] == "insufficient"
    assert answer["blocks"] == answer["sources"] == []


def test_ranking_requires_a_measure_but_can_use_one_given_in_context():
    from rag.planner import ranking_followup

    question = "رتّب طرق الشحن حسب الأداء"
    assert ranking_followup(question, question)
    assert not ranking_followup(question, "الأداء هنا يعني سرعة التسليم. " + question)
    assert not ranking_followup("أي عرض أعلى ربحية؟", "أي عرض أعلى ربحية؟")


@pytest.mark.parametrize(("action", "question"), [
    ("clarify", "ناخد قرض ولا ندور على منحة؟ اختارلنا واحدة."),
    ("explain", "إيه الجوانب اللي أقارن فيها بين قرض ومنحة؟"),
    ("look_up", "هل فيه نتيجة موثقة عن أثر منحة على المنتجين في الحي بتاعي الشهر ده؟"),
    ("review_lookup", "هل اتوثق نسبة قبول القروض للورش في مدينتي السنة دي؟"),
])
def test_research_decision_uses_missing_inputs_separately_from_missing_evidence(database, action, question):
    followup = "إيه الأهم عندكم حاليًا سرعة الحصول على الفلوس ولا تكلفة التمويل؟"
    content = {"interpretation": "Find evidence or explain the funding options.",
               "intent": "research", "facet": "general", "operation": "none", "issue": "none"}
    def provider(request):
        payload = json.loads(request.content)
        properties = payload["format"]["properties"]
        if "deliverable" in properties:
            deliverable = {"clarify": "decision", "explain": "method"}.get(action, "fact")
            result = {"request": "Funding evidence", "deliverable": deliverable, "search_terms": "loans grants Egypt",
                      "missing_detail": "Choice criterion" if action == "clarify" else "",
                      "clarification": followup if action == "clarify" else ""}
        elif "blocks" in properties:
            mode = "method" if action == "explain" else "look_up"
            assert json.loads(payload["messages"][1]["content"])["evidence_mode"] == mode
            result = json.loads(candidate(status="insufficient" if action == "look_up" else "answered")
                                ["candidates"][0]["content"]["parts"][0]["text"])
        elif "supported_blocks" in properties:
            assert action in {"review_lookup", "explain"}
            evidence = json.loads(payload["messages"][1]["content"])
            assert evidence["question"] == question and evidence["blocks"][0]["citations"] == [1]
            result = {"supported_blocks": [1] if action == "explain" else []}
        elif "verdict" in properties:
            assert action == "clarify"
            result = {"verdict": "needed_for_answer", "search_terms": ""}
        else:
            assert "interpretation" in properties
            result = content
        return httpx.Response(200, json={"done": True, "done_reason": "stop",
                                         "message": {"content": json.dumps(result)}})

    library = TestLibrary(database)
    settings = Settings(provider="ollama", model="gemma3:4b", semantic_planner=True)
    app = create_app(settings=settings, retriever=library, transport=httpx.MockTransport(provider))
    with TestClient(app, base_url="http://localhost") as client:
        response = client.post("/api/chat", json={"question": question})
    assert response.status_code == 200
    answer = response.json()
    if action == "clarify":
        assert answer["route"] == "clarification"
        assert answer["limitations"] == followup
        assert answer["sources"] == answer["blocks"] == [] and not library.queries
    else:
        assert answer["route"] == "retrieval" and library.queries
        assert bool(answer["sources"]) == (action == "explain")


@pytest.mark.parametrize(("message", "intent", "text"), [
    ("اهلا", "greeting", "أهلاً!"),
    ("أهــلاً، إزيّك؟ 👋", "greeting", "أهلاً!"),
    ("السَّلام عليكم ورحمة الله وبركاته", "salaam", "وعليكم السلام!"),
    ("إزيك؟", "check_in", "جاهز أساعدك"),
    ("انت مين؟", "identity", "أنا FinChat"),
    ("ايوه انت مين؟", "identity", "أنا FinChat"),
    ("أهلاً، مين حضرتك؟", "identity", "أنا FinChat"),
    ("مين اللي عملك؟", "identity", "بشمهندس عبدالرحمن أمين"),
    ("Okay, what's your name?", "identity", "I'm FinChat"),
    ("Who built you?", "identity", "Abdelrhman Ameen"),
    ("انهارده يوم ايه؟", "date", "بتوقيت القاهرة"),
    ("What's today's date?", "date", "Today in Cairo"),
    ("تمام، فهمت", "acknowledgment", "تمام."),
    ("Thanks!", "thanks", "You're welcome!"),
    ("؟", "clarification", "قولّي سؤالك"),
])
def test_conversation_bypasses_retrieval_and_generation(database, message, intent, text):
    client, library = chat_client(database, lambda _: pytest.fail("Unexpected generation for conversation"))
    with client:
        response = client.post("/api/chat", json={
            "question": message, "previous_questions": ["فيه بحث مصري عن القروض والمنح؟"],
        })
    assert response.status_code == 200
    answer = response.json()
    assert answer["route"] == "conversation"
    assert answer["intent"] == intent
    assert text in answer["blocks"][0]["text"]
    if intent == "identity":
        creator = "Abdelrhman Ameen" if message.isascii() else "عبدالرحمن أمين"
        assert creator in answer["blocks"][0]["text"]
        assert answer["developer_url"] == "https://github.com/Abdelrhman-Ameen"
    else:
        assert "developer_url" not in answer
    assert answer["blocks"][0]["citations"] == answer["sources"] == answer["references"] == []
    assert library.queries == []


def test_financial_input_replaces_stale_echoed_clarification(database):
    client, library = chat_client(database, lambda _: pytest.fail("Unexpected generation for a standalone financial input"))
    stale = "انهارده يوم ايه؟"
    with client:
        response = client.post("/api/chat", json={
            "question": "مصروفاتي 10 الاف دولار",
            "previous_questions": ["ايوه انت مين؟", stale],
            "pending_clarification": stale,
        })
    assert response.status_code == 200
    answer = response.json()
    assert answer["route"] == "clarification"
    assert answer["limitations"] == "تحب أحسب إيه من الرقم ده؟"
    assert answer["context_update"] == {
        "previous_questions": ["مصروفاتي 10 الاف دولار"],
        "pending_clarification": answer["limitations"],
    }
    assert library.queries == []


@pytest.mark.parametrize("message", [
    "أهلاً، إزاي أحسب نقطة التعادل؟", "التمويل", "Hello, how do I price my products?",
    "ايوه انت مين، وإيه حجم السوق؟", "انهارده التضخم كام؟",
    "مصروفاتي 10 الاف دولار، أزاي أحسن دورة الكاش؟",
])
def test_business_request_still_uses_rag(database, message):
    client, library = chat_client(database, lambda _: httpx.Response(200, json=candidate()))
    with client:
        response = client.post("/api/chat", json={"question": message})
    assert response.status_code == 200
    assert response.json()["route"] == "retrieval"
    assert library.queries == [(message, "EGY")]


def test_historical_and_latest_lookup_do_not_call_gemini(database):
    client, _ = chat_client(database, lambda _: pytest.fail("Unexpected Gemini call"))
    with client:
        historical = client.post("/api/chat", json={"question": "كام التضخم في مصر سنة ٢٠٢٤؟"}).json()
        assert historical["route"] == "historical_indicator"
        assert "28.27059" in historical["blocks"][0]["text"]
        assert "date=2024" in historical["sources"][0]["url"]
        today = client.post("/api/chat", json={"question": "سعر الدولار النهاردة في مصر؟"}).json()
        assert today["route"] == "indicator_unavailable"
        assert today["status"] == "insufficient"
        assert today["references"][0]["id"] == "eg-cbe-exchange"
        monthly = client.post("/api/chat", json={"question": "كام التضخم في يناير 2024؟"}).json()
        assert monthly["status"] == "insufficient"
        assert monthly["blocks"] == []


def test_egypt_october_cpi_uses_the_dated_local_source(database):
    library = TestLibrary(database)
    with closing(connect_readonly(database)) as db:
        payload, = db.execute("SELECT payload FROM evidence WHERE id = 'eg-cbe-cpi-2026-10'").fetchone()
        library.by_id["eg-cbe-cpi-2026-10"] = json.loads(payload)
    app = create_app(settings=Settings(), retriever=library)
    with TestClient(app, base_url="http://localhost") as client:
        answer = client.post("/api/chat", json={"question": "كام التضخم في مصر في أكتوبر ٢٠٢٦؟"}).json()
        assert answer["route"] == "dated_indicator"
        assert "12.7%" in answer["blocks"][0]["text"]
        assert answer["sources"][0]["published"] == "2026-11"
        historical = client.post("/api/chat", json={"question": "كام التضخم في مصر في أكتوبر 2024؟"}).json()
        assert historical["status"] == "insufficient"


def test_in_progress_cpi_month_reuses_last_published_observation(database, monkeypatch):
    from datetime import date

    from rag.indicators import egypt_cpi_snapshot_cutoff

    today = date(2026, 11, 28)
    monkeypatch.setattr("rag.workflow.egypt_cpi_snapshot_cutoff",
                        lambda q, c: egypt_cpi_snapshot_cutoff(q, c, today=today))
    library = TestLibrary(database)
    with closing(connect_readonly(database)) as db:
        payload, = db.execute("SELECT payload FROM evidence WHERE id = 'eg-cbe-cpi-2026-10'").fetchone()
        library.by_id["eg-cbe-cpi-2026-10"] = json.loads(payload)
    searches = []

    def provider(request):
        assert request.url.host == "mcp.exa.ai"
        searches.append(json.loads(request.content)["params"]["arguments"]["query"])
        if len(searches) == 1:
            return httpx.Response(429)
        cpi_url = library.by_id["eg-cbe-cpi-2026-10"]["source"].split("#", 1)[0]
        return httpx.Response(200, json={"id": 1, "result": {"content": [{"type": "text", "text":
            f"Title: October CPI\nURL: {cpi_url}\nPublished: 2026-11\n"
            "Highlights:\nAnnual urban headline inflation reached 12.7 percent in October 2026."}]}})

    settings = Settings(provider="ollama", model="qwen3.5:9b", web_search="exa")
    app = create_app(settings=settings, retriever=library, transport=httpx.MockTransport(provider))
    with TestClient(app, base_url="http://localhost") as client:
        for question in ("التضخم في مصر وصل كام 2026", "التضخم حتي عام 2026 شهر 11"):
            answer = client.post("/api/chat", json={"question": question}).json()
            assert answer["route"] == "dated_indicator"
            assert "أكتوبر 2026" in answer["blocks"][0]["text"]
            assert "12.7%" in answer["blocks"][0]["text"]
            assert "2026-11-28" in answer["limitations"]
        assert not searches
        followup = client.post("/api/chat", json={
            "question": "طب سيرش علي النت", "previous_questions": [question],
        }).json()
        assert len(searches) == 1 and "CPI inflation" in searches[0]
        assert followup["web_search"]["status"] == "unavailable"
        assert "12.7%" in followup["blocks"][0]["text"]
        verified = client.post("/api/chat", json={
            "question": "طيب ابحث على النت", "previous_questions": [question, "طب سيرش علي النت"],
        }).json()
        assert len(searches) == 2
        assert verified["route"] == "web_search"
        assert verified["sources"][0]["origin"] == "web"
    assert egypt_cpi_snapshot_cutoff("التضخم المتوقع في مصر في نوفمبر 2026", "EGY", today=today) is None
    assert egypt_cpi_snapshot_cutoff("التضخم في نوفمبر 2026", "EGY", today=date(2026, 12, 1)) is None


def test_egyptian_chicken_shop_profit_question_returns_operating_steps_when_model_abstains(database):
    question = "هل محلات الفراخ بتكسب في مصر ولا افكر في فكرة جديدة؟"
    assert food_route(question) == "profit"
    assert food_route("إيه أثر الدولار على محلات الملابس في مصر؟") is None
    anchors, _, _ = search_profile(food_route(question), "EGY")
    library = TestLibrary(database)
    with closing(connect_readonly(database)) as db:
        library.records = [
            json.loads(db.execute("SELECT payload FROM evidence WHERE id = ?", (identity,)).fetchone()[0])
            for identity in anchors
        ]
    app = create_app(settings=Settings(api_key="unit-test-key"), retriever=library,
                     transport=httpx.MockTransport(lambda _: httpx.Response(200, json=candidate(status="insufficient"))))
    with TestClient(app, base_url="http://localhost") as client:
        response = client.post("/api/chat", json={"question": question}).json()
    assert response["status"] == "partial"
    assert "هامش" in response["blocks"][0]["text"]
    assert "0.27" not in str(response["blocks"]) and "الدواجن" not in str(response["blocks"])
    assert {source["id"] for source in response["sources"]} == set(anchors)


@pytest.mark.parametrize(("question", "expected_text"), [
    ("أدرس إيه قبل ما أفتح فرع جديد؟", "للتعادل"),
    ("أفكر أفتح فرع لمحل ملابس في مدينة نصر، أبدأ بإيه؟", "للتعادل"),
    ("What should I check before opening a second branch?", "break-even"),
])
def test_branch_opening_uses_cited_guidance_when_generation_has_invalid_citations(database, question, expected_text):
    route = decision_route(question)
    assert route == "business_expansion"
    assert decision_route("فين أقرب فرع للبنك؟") is None
    assert decision_route("أفتح فرع جديد لمطعم؟") == "branch"
    library = TestLibrary(database)
    anchors, _, _ = search_profile(route, "EGY")
    with closing(connect_readonly(database)) as db:
        library.records = [
            json.loads(db.execute("SELECT payload FROM evidence WHERE id = ?", (identifier,)).fetchone()[0])
            for identifier in anchors
        ]
    invalid = candidate(citations=(-1,))["candidates"][0]["content"]["parts"][0]["text"]
    transport = httpx.MockTransport(lambda _: httpx.Response(
        200, json={"done": True, "done_reason": "stop", "message": {"content": invalid}}
    ))
    settings = Settings(model="gemma3:4b", provider="ollama")
    application = create_app(settings=settings, retriever=library, transport=transport)
    with TestClient(application, base_url="http://localhost") as client:
        result = client.post("/api/chat", json={"question": question})
    assert result.status_code == 200
    body = result.json()
    assert body["route"] == route
    assert body["status"] == "partial"
    assert [source["id"] for source in body["sources"]] == list(anchors)
    assert [block["citations"] for block in body["blocks"]] == [[1], [2]]
    assert expected_text in body["blocks"][1]["text"]


def test_arabic_book_request_adds_bilingual_subject_terms():
    query, egypt_scope = book_query("عندك كتب عن الاقتصاد المصري؟")
    assert egypt_scope and "Egypt Egyptian economy macroeconomic" in query
    assert book_query("كام التضخم في مصر؟") is None


def test_book_lookup_returns_distinct_egyptian_book_pages_without_generation(database):
    question = "عايز كتب عن الاقتصاد المصري وخصوصا دخل الأسر وتصرفات الشراء"
    query, egypt_scope = book_query(question)
    library = TestLibrary(database)
    with closing(connect_readonly(database)) as db:
        library.records = rank(db, query, limit=6, book_search=True, egypt_books=egypt_scope)
    app = create_app(settings=Settings(api_key="unit-test-key"), retriever=library,
                     transport=httpx.MockTransport(lambda _: pytest.fail("Unexpected generation for a catalog lookup")))
    with TestClient(app, base_url="http://localhost") as client:
        body = client.post("/api/chat", json={"question": question}).json()
    assert body["route"] == "book_lookup"
    assert body["status"] == "answered"
    assert any("Inside Inequality" in source["title"] for source in body["sources"])
    assert all("#page=" in source["url"] for source in body["sources"])
    assert len({source["title"] for source in body["sources"]}) == len(body["sources"])


def test_numeric_lookup_respects_comparison_currency_and_coverage(database):
    client, _ = chat_client(database, lambda _: pytest.fail("Unexpected Gemini call"))
    with client:
        comparison = client.post("/api/chat", json={"question": "قارن التضخم بين مصر والمغرب سنة 2024"}).json()
        assert comparison["status"] == "answered"
        assert {source["id"] for source in comparison["sources"]} == {
            "wdi-fp.cpi.totl.zg-egy-2024", "wdi-fp.cpi.totl.zg-mar-2024",
        }
        core = client.post("/api/chat", json={"question": "التضخم الأساسي في مصر سنة 2024؟"}).json()
        assert core["status"] == "insufficient"
        euro = client.post("/api/chat", json={"question": "سعر الصرف من اليورو للجنيه في 2024؟"}).json()
        assert euro["status"] == "insufficient"
        covered = client.post("/api/chat", json={"question": "التضخم في أمريكا سنة 2024؟"}).json()
        assert covered["sources"][0]["id"] == "wdi-fp.cpi.totl.zg-usa-2024"
        outside = client.post("/api/chat", json={"question": "التضخم في أمريكا سنة 2009؟"}).json()
        assert outside["status"] == "insufficient"
        assert outside["sources"] == []


def test_market_assessment_keeps_sector_and_geography_tied_to_sources(database):
    library = TestLibrary(database)
    with closing(connect_readonly(database)) as db:
        library.by_id = {
            identifier: json.loads(payload) for identifier, payload in db.execute(
                "SELECT id, payload FROM evidence WHERE id LIKE 'eg-startup-%' OR id = 'eg-itida-ecosystem-2026'"
            )
        }
    output = market_assessment("What are the prospects for fintech startups in Egypt?", "EGY", library, False)
    assert output
    draft, sources = output
    assert draft.status == "partial"
    assert sources[0]["id"] == "eg-startup-fintech-market-2026"
    assert sources[1]["id"] == "eg-itida-ecosystem-2026"
    assert [block.citations for block in draft.blocks] == [[1], [2]]
    assert market_assessment("fintech startups in Morocco", "EGY", library, False) is None
    assert market_assessment("fintech startups in 2017", "EGY", library, False) is None


def test_chat_processing_deadline_has_a_retryable_response(database, monkeypatch):
    import asyncio

    async def slow_context(*args, **kwargs):
        await asyncio.sleep(60)

    monkeypatch.setattr("rag.app.CHAT_DEADLINE", 0.01)
    monkeypatch.setattr("rag.workflow.resolve_turn", slow_context)
    client, _ = chat_client(database, lambda _: pytest.fail("Unexpected provider call"))
    with client:
        response = client.post("/api/chat", json={"question": "What should I measure here?"})
    assert response.status_code == 504
    assert response.json()["error"]["code"] == "chat_deadline"
    assert response.headers["X-Request-ID"]


def test_followup_reuses_previous_topic_for_retrieval(database):
    client, library = chat_client(database, lambda _: httpx.Response(200, json=candidate()))
    with client:
        result = client.post("/api/chat", json={
            "question": "طب العينة كانت مين؟",
            "previous_questions": ["فيه بحث مصري عن القروض والمنح؟", "تمام", "شكراً"],
        })
    assert result.status_code == 200
    assert "القروض والمنح" in library.queries[0][0]
    assert "شكراً" not in library.queries[0][0]


def test_quota_failure_is_clear_and_secrets_are_not_in_error(database):
    client, _ = chat_client(database, lambda _: httpx.Response(429, json={"message": "server included unit-test-key"}))
    with client:
        result = client.post("/api/chat", json={"question": "إيه الدراسات المتاحة؟"})
    assert result.status_code == 429
    assert result.json()["error"]["code"] == "provider_quota"
    assert "unit-test-key" not in result.text


def test_local_origin_payload_and_missing_key_errors(database):
    client, _ = chat_client(database, lambda _: pytest.fail("Unexpected Gemini call"), key="")
    with client:
        assert client.post("/api/chat", content="{}", headers={"Content-Type": "text/plain"}).status_code == 415
        assert client.post("/api/chat", json={"question": "  "}).status_code == 422
        assert client.post("/api/chat", json={"question": "?" * 901}).status_code == 422
        assert client.post("/api/chat", json={"question": "?" * 20_000}).status_code == 413
        assert client.post("/api/chat", json={"question": "test"}, headers={"Origin": "https://example.com"}).status_code == 403
        response = client.post("/api/chat", json={"question": "إيه أبحاث التمويل؟"})
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "api_key_missing"


def test_ollama_serves_cited_answers_without_a_cloud_request(database):
    paths = []

    def provider(request):
        assert request.url.host == "127.0.0.1"
        assert "x-goog-api-key" not in request.headers
        paths.append(request.url.path)
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "gemma3:4b"}]})
        assert request.url.path == "/api/chat"
        body = json.loads(request.content)
        assert body["model"] == "gemma3:4b"
        assert body["format"]["type"] == "object"
        citation_items = body["format"]["$defs"]["AnswerBlock"]["properties"]["citations"]["items"]
        assert citation_items["enum"] == [1]
        assert json.loads(body["messages"][1]["content"])["evidence"][0]["number"] == 1
        text = candidate()["candidates"][0]["content"]["parts"][0]["text"]
        return httpx.Response(200, json={"done": True, "done_reason": "stop", "message": {"content": text}})

    settings = Settings(model="gemma3:4b", provider="ollama")
    application = create_app(
        settings=settings, retriever=TestLibrary(database), transport=httpx.MockTransport(provider)
    )
    with TestClient(application, base_url="http://localhost") as client:
        status = client.get("/api/status").json()
        assert status["provider"] == "ollama" and status["ready"] is True
        response = client.post("/api/chat", json={"question": "فيه دراسة عن التمويل؟"})
    assert response.status_code == 200
    assert response.json()["sources"][0]["id"] == "eg-microfinance-rct"
    assert paths == ["/api/tags", "/api/chat"]


def test_ollama_retries_invalid_citations_before_showing_an_answer(database):
    calls = []

    def provider(request):
        payload = json.loads(request.content)
        calls.append(payload)
        refs = (2,) if len(calls) == 1 else (1,)
        text = candidate(citations=refs)["candidates"][0]["content"]["parts"][0]["text"]
        return httpx.Response(200, json={"done": True, "done_reason": "stop", "message": {"content": text}})

    settings = Settings(provider="ollama", model="gemma3:4b")
    app = create_app(settings=settings, retriever=TestLibrary(database), transport=httpx.MockTransport(provider))
    with TestClient(app, base_url="http://localhost") as client:
        reply = client.post("/api/chat", json={"question": "إيه اللي بتقوله الدراسات عن أثر التمويل؟"})
    assert reply.status_code == 200
    assert reply.json()["blocks"][0]["citations"] == [1]
    assert len(calls) == 2
    assert calls[0]["messages"][1] == calls[1]["messages"][1]
    assert "Retry" in calls[1]["messages"][0]["content"]


def test_ollama_missing_model_reports_unavailable(database):
    settings = Settings(model="gemma3:4b", provider="ollama")
    application = create_app(
        settings=settings, retriever=TestLibrary(database),
        transport=httpx.MockTransport(lambda _: httpx.Response(404)),
    )
    with TestClient(application, base_url="http://localhost") as client:
        assert client.get("/api/status").json()["ready"] is False
        response = client.post("/api/chat", json={"question": "فيه دراسة عن التمويل؟"})
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "ollama_model_missing"


@pytest.mark.parametrize(
    ("question", "scenario", "route", "searched"),
    [
        ("What did the survey find about grants?", "local", "retrieval", False),
        ("Which year did the issuing body publish the new market study?", "lookup", "web_search", True),
        ("Which survey is better?", "clarify", "clarification", False),
        ("How much revenue did my store earn in March?", "private", "retrieval", False),
        ("When did the authority publish the compliance manual?", "no_web_results", "retrieval", True),
        ("إمتى الجهة نشرت دليل الالتزام؟", "no_web_results", "retrieval", True),
        ("Where did the issuing body publish its survey?", "blocked", "retrieval", True),
        ("طب سيرش علي النت", "followup", "web_search", True),
        ("Search online", "no_subject", "clarification", False),
    ],
)
@pytest.mark.parametrize("stream", [False, True])
def test_web_is_a_public_evidence_fallback(database, question, scenario, route, searched, stream):
    outbound = []
    search_query = "World Bank Egypt market study official release 2025"

    def provider(request):
        payload = json.loads(request.content)
        if request.url.host == "mcp.exa.ai":
            outbound.append(payload)
            assert payload["params"]["arguments"]["query"] == "Egypt world bank market study official release 2025"
            assert payload["params"]["name"] == "web_search_exa"
            if scenario == "blocked":
                return httpx.Response(429)
            if scenario == "no_web_results":
                return httpx.Response(200, json={"jsonrpc": "2.0", "id": 1, "result": {"content": []}})
            message = {"jsonrpc": "2.0", "id": 1, "result": {"content": [{"type": "text", "text":
                "Title: Market study\nURL: https://example.org/study\nPublished: 2025-04-02\n"
                "Highlights:\nThe issuing body published the Egypt market study in 2025."}]}}
            return httpx.Response(200, content="data: " + json.dumps(message) + "\n\n",
                                  headers={"Content-Type": "text/event-stream"})
        assert request.url.host == "127.0.0.1"
        properties = payload["format"]["properties"]
        if "followup" in properties:
            assert scenario not in {"private", "local", "no_subject"}
            if scenario == "followup":
                data = json.loads(payload["messages"][1]["content"])
                assert data["question"] == "Which year did the issuing body publish the new market study?"
            result = {"action": "clarify" if scenario == "clarify" else "search_public",
                      "query": search_query, "followup": "Which survey outcome matters to you?"}
        elif "supported_blocks" in properties:
            result = {"supported_blocks": [1]}
        elif "blocks" in properties:
            result = {"status": "answered", "limitations": "", "blocks": [
                {"text": "The market study was published in 2025." if scenario in {"lookup", "followup"} else
                 "The Egyptian experiment compared loans and grants.", "citations": [1]},
            ]}
        else:
            pytest.fail("Unexpected provider request")
        return httpx.Response(200, json={"done": True, "done_reason": "stop",
                                         "message": {"content": json.dumps(result)}})

    settings = Settings(provider="ollama", model="qwen3.5:9b", web_search="exa")
    library = TestLibrary(database, empty=scenario not in {"local", "followup"})
    app = create_app(settings=settings, retriever=library, transport=httpx.MockTransport(provider))
    with TestClient(app, base_url="http://localhost") as client:
        history = (["Which year did the issuing body publish the new market study?"] if scenario == "followup" else [])
        headers = {"Accept": CHAT_EVENTS} if stream else {}
        response = client.post("/api/chat", json={"question": question, "previous_questions": history}, headers=headers)
    assert response.status_code == 200
    if stream:
        assert response.headers["Content-Type"].startswith(CHAT_EVENTS)
        events = [json.loads(line) for line in response.text.splitlines()]
        stages = [] if scenario in {"followup", "no_subject"} else ["knowledge_base"]
        if searched:
            stages.append("web")
        assert events[:-1] == [{"type": "search", "source": stage} for stage in stages]
        assert events[-1]["type"] == "result" and events[-1]["http_status"] == 200
        answer = events[-1]["data"]
    else:
        answer = response.json()
    assert answer["route"] == route
    assert len(outbound) == int(searched)
    if scenario in {"lookup", "followup"}:
        assert answer["sources"][0]["origin"] == "web"
        assert answer["sources"][0]["url"] == "https://example.org/study"
        assert answer["web_search"]["status"] == "answered"
    if scenario == "blocked":
        assert answer["status"] == "insufficient" and answer["web_search"]["status"] == "unavailable"
        assert "Web search is temporarily unavailable." in answer["limitations"]
    if scenario == "no_web_results":
        assert answer["web_search"]["status"] == "not_found"
        if question.isascii():
            assert "I searched the web" in answer["limitations"]
            assert "report name or publisher" in answer["limitations"]
        else:
            assert answer["limitations"].startswith("بحثت على النت. المصادر اللي عندي")
    if scenario == "private":
        assert "share the details" in answer["limitations"]
    assert "couldn't find enough direct evidence" not in answer["limitations"]


@pytest.mark.parametrize("inline_rate", [True, False])
def test_currency_range_uses_the_supplied_rate_without_retrieval(database, inline_rate):
    client, library = chat_client(database, lambda _: pytest.fail("Currency conversion uses supplied figures"))
    question = "مصروفاتي 30 ألف جنيه وإيراداتي 20 ألف جنيه. بكسب ولا بخسر مع ربح إضافي من 200 لـ250 دولار شهريًا؟"
    with client:
        if inline_rate:
            question += "\nسعر الدولار 56"
        first = client.post("/api/chat", json={"question": question})
        assert first.status_code == 200
        result = first.json()
        if not inline_rate:
            assert result["context_update"]["pending_clarification"] == "هتحسب كل دولار بكام جنيه مصري؟"
            followup = client.post("/api/chat", json={"question": "سعر التحويل 56 جنيه", **result["context_update"]})
            assert followup.status_code == 200
            result = followup.json()
    assert result["route"] == "calculation"
    assert "1,200 إلى 4,000 جنيه" in result["blocks"][0]["text"]
    assert "-10,000" in result["limitations"]
    assert result["sources"] == [] and library.queries == []


@pytest.mark.parametrize("age", [1, 120])
def test_public_search_uses_only_the_official_topic_in_a_mixed_financing_request(database, age):
    from datetime import date, timedelta
    day = date.today() - timedelta(days=age)
    private_text = "مشروعي الطحان ورقم الطلب CLIENT-R5 ومبلغ التمويل 7854321 جنيه"
    question = f"هل اجتماع البنك المركزي الأخير يأثر على {private_text}؟"
    outbound = []

    def provider(request):
        payload = json.loads(request.content)
        if request.url.host == "mcp.exa.ai":
            outbound.append(payload["params"]["arguments"]["query"])
            response = (f"Title: MPC Press Release {day:%d %B %Y}\nURL: https://cbe.org.eg/statement\n"
                        f"Published: {day.isoformat()}\nHighlights:\nThe MPC decided to raise key policy rates by 100 bps. "
                        "The overnight deposit rate, overnight lending rate, and the rate of the main operation "
                        "were raised to 20 percent, 21 percent, and 20.5 percent, respectively.")
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": 1,
                                              "result": {"content": [{"type": "text", "text": response}]}})
        pytest.fail("Unverified releases must not reach the generator")

    settings = Settings(provider="ollama", model="qwen3.5:9b", web_search="exa")
    app = create_app(settings=settings, retriever=TestLibrary(database, empty=True),
                     transport=httpx.MockTransport(provider))
    with TestClient(app, base_url="http://localhost") as client:
        response = client.post("/api/chat", json={"question": question, "previous_questions": [
            "مبيعاتي عند المحل 9999876 ورقم تليفوني 01001234567.",
        ]})
    assert response.status_code == 200
    assert outbound == [
        "site:cbe.org.eg Central Bank of Egypt latest Monetary Policy Committee decision MPC press release overnight lending rate",
    ]
    answer = response.json()
    if age > 65:
        assert not answer["sources"] and not answer["blocks"]
        assert answer["web_search"]["status"] == "not_found"
        return
    assert answer["route"] == "web_search"
    assert answer["sources"][0]["url"] == "https://cbe.org.eg/statement"
    assert "21٪" in answer["blocks"][0]["text"]
    assert "ثابت ولا متغير" in answer["limitations"]


def test_ollama_rejects_nonlocal_endpoints():
    with pytest.raises(ValueError, match="loopback"):
        Ollama("https://example.com", "gemma3:4b", None)


def test_public_web_fallback_can_complete_a_partial_local_answer(database, monkeypatch):
    from rag.planner import ResearchQuery

    async def route(*args):
        return None, [], ""

    async def research(*args):
        return ResearchQuery(deliverable="fact", request="Identify the experiment and bulletin release.",
                             missing_detail="", clarification="", search_terms="experiment bulletin")

    monkeypatch.setattr("rag.workflow.route_turn", route)
    monkeypatch.setattr("rag.workflow.plan_research", research)
    searched = False

    def provider(request):
        nonlocal searched
        payload = json.loads(request.content)
        if request.url.host == "mcp.exa.ai":
            searched = True
            return httpx.Response(200, json={"id": 1, "result": {"content": [{"type": "text", "text":
                "Title: Official bulletin\nURL: https://example.org/bulletin\nPublished: 2025\n"
                "Highlights:\nThe bulletin was released in 2025."}]}})
        fields = payload["format"]["properties"]
        if "followup" in fields:
            context = json.loads(payload["messages"][1]["content"])
            assert "bulletin" in context["missing_detail"]
            result = {"action": "search_public", "query": "official bulletin publication date", "followup": ""}
        elif "supported_blocks" in fields:
            result = {"supported_blocks": [1]}
        else:
            assert "blocks" in fields
            result = {
                "status": "answered" if searched else "partial",
                "limitations": "" if searched else "The bulletin date still needs checking.",
                "blocks": [{"text": "The bulletin was released in 2025." if searched else
                            "The Egyptian experiment compared loans and grants.", "citations": [1]}],
            }
        return httpx.Response(200, json={"done": True, "done_reason": "stop",
                                         "message": {"content": json.dumps(result)}})

    settings = Settings(provider="ollama", model="qwen3.5:9b", semantic_planner=True, web_search="exa")
    app = create_app(settings=settings, retriever=TestLibrary(database), transport=httpx.MockTransport(provider))
    with TestClient(app, base_url="http://localhost") as client:
        response = client.post("/api/chat", json={
            "question": "What happened in the loans versus grants experiment and when was the bulletin released?"
        })
    answer = response.json()
    assert answer["route"] == "web_search"
    assert [source["origin"] for source in answer["sources"]] == ["curated", "web"]
    assert [block["citations"] for block in answer["blocks"]] == [[1], [2]]


def test_page_uses_versioned_assets_and_revalidates_static_files(database, tmp_path):
    client, _ = chat_client(database, lambda _: pytest.fail("Unexpected Gemini call"))
    with client:
        page = client.get("/")
        assert page.headers["cache-control"] == "no-store"
        css_url = page.text.split('href="/assets/chat.css?v=', 1)[1].split('"', 1)[0]
        assert len(css_url) == 16
        assert f"/assets/chat.js?v={css_url}" in page.text
        asset = client.get(f"/assets/chat.css?v={css_url}")
        assert asset.status_code == 200
        assert asset.headers["cache-control"] == "no-cache"

    (tmp_path / "index.html").write_text("__ASSET_VERSION__", encoding="utf-8")
    asset_path = tmp_path / "chat.css"
    asset_path.write_text("old", encoding="utf-8")
    old_version = frontend_page(tmp_path)
    asset_path.write_text("new", encoding="utf-8")
    assert frontend_page(tmp_path) != old_version


@pytest.mark.parametrize("translated,expected_status", [
    ("الدليل من سنة ٢٠٢٠ ومش كافي نحكم على كل القطاعات.", "partial"),
    ("الدليل من سنة ٢٠٢٦ ومش كافي نحكم على كل القطاعات.", "insufficient"),
    ("Only evidence from 2020 is available.", "insufficient"),
])
def test_ollama_localizes_qualification_without_changing_citations(database, translated, expected_status):
    calls = []
    def provider(request):
        body = json.loads(request.content)
        calls.append(body)
        if len(calls) == 1:
            content = {"status": "partial", "blocks": [{"text": "التقرير بيتكلم عن قيود الاستثمار.", "citations": [1]}],
                       "limitations": "Only evidence from 2020 is available."}
        else:
            assert list(json.loads(body["messages"][1]["content"])) == ["limitations"]
            content = {"limitations": translated}
        return httpx.Response(200, json={"done": True, "done_reason": "stop", "message": {"content": json.dumps(content)}})
    library = TestLibrary(database)
    with closing(connect_readonly(database)) as db:
        library.records = [json.loads(db.execute("SELECT payload FROM evidence WHERE id='eg-cpsd-sectors'").fetchone()[0])]
    application = create_app(settings=Settings(model="gemma3:4b", provider="ollama"),
                             retriever=library, transport=httpx.MockTransport(provider))
    with TestClient(application, base_url="http://localhost") as client:
        result = client.post("/api/chat", json={"question": "هل السوق مناسب للاستثمار؟"}).json()
    assert len(calls) == 2 and result["status"] == expected_status
    if expected_status == "partial":
        assert result["limitations"] == translated
        assert result["blocks"] == [{"text": "التقرير بيتكلم عن قيود الاستثمار.", "citations": [1]}]
    else:
        assert result["blocks"] == result["sources"] == []


def test_country_followup_uses_new_country_and_keeps_year_and_language(database):
    client, _ = chat_client(database, lambda _: pytest.fail("Unexpected generation"))
    with client:
        result = client.post("/api/chat", json={"question": "What about Tunisia?",
                             "previous_questions": ["What was inflation in Egypt in 2022?"]}).json()
    assert result["route"] == "historical_indicator"
    assert [source["id"] for source in result["sources"]] == ["wdi-fp.cpi.totl.zg-tun-2022"]
    assert "Annual consumer price inflation" in result["blocks"][0]["text"]


def test_school_followup_and_actual_companies(database):
    client, lib = chat_client(database, lambda _: pytest.fail("Unexpected generator call"))
    with closing(connect_readonly(database)) as db:
        for key in ("eg-cira-school-results-fy2025", "ae-taaleem-school-results-fy2024", "food-break-even"):
            lib.by_id[key] = json.loads(db.execute("SELECT payload FROM evidence WHERE id=?", (key,)).fetchone()[0])
    with client:
        for q, history in [("هل المدارس تكسب في مصر؟", []), ("أقصد المدارس التعليمية", ["كم كان التضخم في مصر؟", "هل المدارس تكسب في مصر؟"])]:
            result = client.post("/api/chat", json={"question": q,"previous_questions": history}).json()
            assert result["route"] == "school_economics"
            first, second, method = result["blocks"]
            assert "مصر" in first["text"] and "خسارة معدلة 167.1 مليون جنيه" in first["text"]
            assert "الإمارات" in second["text"] and "قبل الضريبة 182 مليون درهم" in second["text"]
            assert "تعادل" in method["text"] and "200 مليون" not in str(result)
            assert [s["number"] for s in result["sources"]] == [1,2,3]


@pytest.mark.parametrize("question,claim", [
    ("هل فيه 200 مليون خارج التعليم في مصر؟", "في مصر فيه 200 مليون خارج التعليم."),
    ("هل المدارس تكسب؟", "في تركيا فيه 200 مليون خارج التعليم."),
    ("هل المدارس تكسب؟", "فيه 200 مليار شاب خارج التعليم."),
])
def test_catalogue_country_and_user_numbers_do_not_localize_global_stat(question, claim):
    source = {"countries":["Türkiye"], "origin":"publisher",
              "text":"This is a global problem: 200 million adolescents are out of school."}
    egypt = {"regions":["EGY"],"origin":"curated","text":"مصر عندها مدارس خاصة.","finding_ar":"مصر عندها مدارس خاصة.","scope":"Egypt"}
    block = AnswerBlock(text=claim,citations=[1,2])
    assert check_block(block,[source,egypt],question,"EGY",True) is None


def test_foreign_result_keeps_its_geography_and_scale():
    source = {"origin":"curated", "regions":["NGA"], "text":"في نيجيريا العينة حققت 3 مليون.", "finding_ar":"في نيجيريا العينة حققت 3 مليون.", "scope":"Nigeria"}
    result = check_block(AnswerBlock(text="العينة حققت 3 مليون.", citations=[1]),[source],"هل المشروع يكسب؟","EGY",True)
    assert result and "نيجيريا" in result.text
    assert check_block(AnswerBlock(text="العينة حققت 3 مليار.", citations=[1]),[source],"هل المشروع يكسب؟","EGY",True) is None


def test_comparison_recognizes_arabic_conjunction(database):
    client, _ = chat_client(database, lambda _: pytest.fail("Unexpected generator call"))
    with client:
        r = client.post("/api/chat", json={"question":"قارن التضخم في المغرب وتونس في 2022 و2023"}).json()
    assert len(r["sources"]) == 4


def test_euro_and_daily_fx_do_not_use_annual_dollar_series(database):
    client, _ = chat_client(database, lambda _: pytest.fail("Unexpected generator call"))
    with client:
        for question in ("What was the Egyptian pound to euro exchange rate in 2020?",
                         "سعر بيع الدولار في مصر يوم 2024-03-06 كان كام؟"):
            r = client.post("/api/chat", json={"question":question}).json()
            assert r["route"] == "indicator_unavailable" and not r["blocks"]


@pytest.mark.parametrize("question", [
    "بص بفكر افتح محل لعب اطفال في الشرقية في مكان مليان اطفال هل ده هيكسب فلوس؟",
    "هل متجر ملابس أطفال مربح في الجيزة؟",
    "Could a stationery shop near a school make money?",
])
def test_retail_feasibility_retrieves_only_cross_sector_methods(question):
    from rag.retrieval import HybridRetriever

    assert decision_route(question) == "retail_feasibility"
    lib = object.__new__(HybridRetriever)
    lib.by_id = {k: {"id":k} for k in ("food-location-demand", "food-break-even", "eg-usda-grain-2026")}
    assert [r["id"] for r in lib.search(question)] == ["food-location-demand", "food-break-even"]
    assert decision_route("عايز دراسة عن ربحية محل الملابس") != "retail_feasibility"
    assert decision_route("ما هي إجراءات ترخيص محل لعب؟") != "retail_feasibility"


def test_expansion_from_users_figures_and_followup(database):
    client, library = chat_client(database, lambda _: pytest.fail("Unexpected generation"))
    question = "لو بكسب مليون جنيه ومصروفي 800 الف محتاج قد ايه عشان احقق دخل كافي يقدر يخليني اتوسع مستقبلا"
    with client:
        def ask(q, history=()):
            return client.post("/api/chat", json={"question": q, "previous_questions": list(history)}).json()
        initial = ask(question)
        assert initial["route"] == "cash_plan" and not initial["sources"]
        assert "200,000 جنيه" in initial["blocks"][0]["text"] and "شهرية ولا سنوية" in initial["limitations"]
        after = ask("٩٠٠ ألف خلال ٣ شهور", [question, "شهريا"])
        assert all(value in after["blocks"][0]["text"] for value in ["300,000", "1,100,000", "100,000"])
        assert "العجز" in ask("دخلي ٨٠ ألف ومصاريفي ١٠٠ ألف وعايز اتوسع")["blocks"][0]["text"]
        assert "مرتين" in ask("بكسب مليون صافي ومصاريفي 800 الف وعايز اتوسع")["blocks"][0]["text"]
        assert "أكتر من عملة" in ask("دخلي 1000 دولار ومصروفي 500 جنيه وعايز اتوسع")["blocks"][0]["text"]
        assert "أكتر من عملة أو فترة" in ask("دخلي مليون سنوي ومصروفي 5000 شهريا وعايز اتوسع")["blocks"][0]["text"]
        assert not library.queries


def test_explicit_sum_ignores_history_and_never_calls_a_provider(database):
    def unexpected(request):
        pytest.fail("Explicit sums must stay local")

    client, library = chat_client(database, unexpected)
    with client:
        response = client.post("/api/chat", json={
            "question": "خمسة الاف + 4k +10",
            "previous_questions": ["ميزانيتي 100000 جنيه"],
            "pending_clarification": "أنهي مبلغ؟",
        }, headers={"Accept": CHAT_EVENTS})
        events = [json.loads(line) for line in response.text.splitlines()]
        assert len(events) == 1 and events[0]["type"] == "result"
        data = events[0]["data"]
        assert data["block_types"] == ["verified_calculation"]
        assert data["route"] == "calculation" and data["status"] == "answered"
        assert "9,010" in data["blocks"][0]["text"]
        receipt = data["calculation"]
        assert receipt["formula"] == "5,000 + 4,000 + 10"
        assert list(receipt["spans"].values()) == ["خمسة الاف", "4k", "10"]
        assert list(receipt["inputs"].values()) == ["5000", "4000", "10"]
        assert not data["context_update"]["pending_clarification"]
        invalid = client.post("/api/chat", json={"question": "4k USD + 10 جنيه + 7"}).json()
        assert invalid["route"] == "clarification"
        assert "calculation" not in invalid and "verified_calculation" not in invalid["block_types"]
        assert not library.queries


def test_semantic_calculation_uses_verified_operands_and_bypasses_search(database):
    requests = []
    def provider(request):
        requests.append(json.loads(request.content))
        if len(requests) == 1:
            content = {"interpretation":"Compute break-even.","intent":"calculate","facet":"food",
                       "operation":"break_even","issue":"none"}
        else:
            content = {"readback":"Unit price, variable cost, fixed cost.",
                       "requested":True,"roles":["price","variable","fixed"]}
        return httpx.Response(200, json={"done":True,"done_reason":"stop",
                                        "message":{"content":json.dumps(content)}})
    library = TestLibrary(database, empty=True)
    settings = Settings(provider="ollama", model="gemma3:4b", semantic_planner=True)
    app = create_app(settings=settings, retriever=library, transport=httpx.MockTransport(provider))
    with TestClient(app, base_url="http://localhost") as client:
        result = client.post("/api/chat", json={
            "question":"في المخبز ببيع الطلب بـ١٦٧ج وبيكلفني ٨٠ج وبصرف ١٤ ألف جنيه ثابت. أحتاج كام طلب عشان أغطي التكاليف؟"
        }).json()
    assert result["route"] == "calculation" and result["sources"] == []
    assert "161" in result["blocks"][0]["text"]
    plan_request = json.loads(requests[0]["messages"][1]["content"])
    assert [entry["id"] for entry in plan_request["amounts"]] == [1, 2, 3]
    assert len(requests) == 2 and not library.queries


@pytest.mark.parametrize("text,operation,operands,expected", [
    ("خصم ١٢٫٥٪ من ٥٨٤ جنيه", "discounted_price", {"rate":1,"price":2}, "511"),
    ("مبيعاتي 12k USD ودفعت 4000 جنيه", "surplus", {"income":1,"cost":2}, "بعملات مختلفة"),
    ("مصاريف 700 والحرق 0", "runway", {"balance":1,"burn":2}, "مفيش مدة نفاد"),
    ("التكلفة 175 والسعر 205", "markup", {"variable":1,"price":2}, "17.14%"),
    ("عدد طلبات 12 سعر 270 تكلفة 110 ثابت 1000", "operating_result",
     {"quantity":1,"price":2,"variable":3,"fixed":4}, "920"),
])
def test_calculation_contract_units_and_rounding(text, operation, operands, expected):
    from rag.planner import Plan, collect_amounts, execute
    plan = Plan(intent="calculate",facet="general",operation=operation,issue="none",operands=operands)
    answer, clarification = execute(plan, collect_amounts(text,[]), text)
    assert expected in answer + clarification


def test_mixed_reply_keeps_calculation_when_generator_fails(database):
    calls = []
    def provider(request):
        calls.append(json.loads(request.content))
        if len(calls) == 1:
            plan = {"interpretation":"Calculate surplus and discuss collections.", "intent":"calculate",
                    "facet":"cash","operation":"surplus","issue":"none"}
        elif len(calls) == 2:
            plan = {"readback":"Receipts followed by expenses.", "requested":True,"roles":["income","cost"]}
        else:
            return httpx.Response(500)
        return httpx.Response(200, json={"done":True,"done_reason":"stop","message":{"content":json.dumps(plan)}})
    library = TestLibrary(database)
    library.search = lambda question, country, *, facet: library.records
    app = create_app(settings=Settings(provider="ollama",model="gemma3:4b",semantic_planner=True),
                     retriever=library,transport=httpx.MockTransport(provider))
    with TestClient(app,base_url="http://localhost") as client:
        body = client.post("/api/chat",json={"question":"جمعت ٦٣ ألف ودفعت ٥٧ ألف. كام الباقي وإزاي أرتّب التحصيل؟"}).json()
    assert body["route"] == "calculation_and_retrieval" and body["status"] == "partial"
    assert "6,000" in body["blocks"][0]["text"] and body["blocks"][0]["citations"] == []
    assert len(calls) == 3
    assert body["sources"] == [] and "blocks" in calls[-1]["format"]["properties"]


def test_explicit_sale_and_purchase_labels_override_swapped_model_roles():
    from rag.planner import Plan, check_unit_prices, collect_amounts, execute
    question = "الماكينة اشتريتها بمبلغ ٣٧٠ وسعرها المقترح ٥٠٠. كام الزيادة على التكلفة؟"
    amounts = collect_amounts(question, [])
    swapped = Plan(intent="calculate",facet="general",operation="markup",issue="none",
                   operands={"price":1,"variable":2})
    checked = check_unit_prices(swapped, amounts)
    assert checked.operands == {"price":2,"variable":1}
    assert "35.14%" in execute(checked, amounts, question)[0]


def test_explicit_payment_correction_retains_the_separate_receipt():
    from rag.planner import Plan, check_cash_correction, collect_amounts, execute
    request = "اللي اتدفع اتعدل لـ٢٥ ألف. كام المتبقي؟"
    history = ["المقبوضات ٨٢ ألف والمدفوعات ١٩ ألف. كام الفائض؟"]
    amounts = collect_amounts(request, history)
    reversed_roles = Plan(intent="calculate",facet="cash",operation="surplus",issue="none",
                          operands={"income":1,"cost":2})
    updated = check_cash_correction(reversed_roles, amounts, request)
    assert updated.operands == {"cost":1,"income":2}
    assert "57,000" in execute(updated, amounts, request)[0]


def test_currency_pending_session_needs_no_evidence_or_external_requests(database):
    client, library = chat_client(database, lambda _: pytest.fail("Expected local advice"), empty=True)
    library.by_id.clear()
    with client:
        session = ""

        def ask(question):
            nonlocal session
            response = client.post("/api/chat", json={"question": question, "session": session})
            assert response.status_code == 200
            data = response.json()
            session = data["context_update"]["session"]
            assert not data["sources"] and "web_search" not in data
            return data

        first = ask("معايا 5 الاف وعايز افتح محل سمك")
        second = ask("هل الرقم ده اصلا يكفي؟")
        for data in (first, second):
            assert data["route"] == "opening_budget" and data["status"] == "partial"
            assert "عملة" in data["limitations"] and data["block_types"] == ["guidance"]
            assert "5,000" in data["blocks"][0]["text"] and "جنيه" not in str(data["blocks"])
            assert "calculation" not in data
        assert first["blocks"] != second["blocks"]
        updated = ask("قصدي ٧ تلاف")
        assert "7,000" in str(updated["blocks"]) and "5,000" not in str(updated["blocks"])
        assert "7,000 دولار" in str(ask("دولار")["blocks"])
        assert "مقدم" in ask("لا")["limitations"]
        assert "مقدم" in ask("طب ده كفاية؟")["limitations"]
        assert ask("٢٠٠٠")["calculation"]["value"] == "5000"
        assert "5,000 دولار" in str(ask("فاضل كام؟")["blocks"])
        assert not library.queries


def test_opening_budget_keeps_the_subject_and_advances(database):
    def offline(request):
        pytest.fail(f"Unexpected request to {request.url.host}")

    client, library = chat_client(database, offline)
    with closing(connect_readonly(database)) as db:
        for key in ("retail-lease-outlay", "food-location-demand", "food-standard-cost"):
            library.by_id[key] = json.loads(db.execute("SELECT payload FROM evidence WHERE id=?", (key,)).fetchone()[0])

    def ask(question, context=None):
        result = client.post("/api/chat", json={"question": question, **(context or {})})
        assert result.status_code == 200
        return result.json()

    with client:
        opening = "عايز اعمل محل فراخ ومعايا 1000 جنيه"
        confirm = "ايوه راس المال 1000 جنيه"
        first = ask(opening)
        assert first["route"] == "opening_budget" and "1,000" in first["blocks"][0]["text"]
        second = ask(confirm, first["context_update"])
        assert second["limitations"] != first["limitations"]
        assert second["context_update"]["previous_questions"] == [opening]
        third = ask("ايوه", second["context_update"])
        assert "المورد" in third["limitations"]
        assert "250 جنيه" in ask("٧٥٠ جنيه", third["context_update"])["blocks"][0]["text"]
        negative = ask("لا", first["context_update"])
        assert "مقدم" in negative["limitations"]
        assert "أكبر" in ask("١٢٠٠", negative["context_update"])["blocks"][0]["text"]
        legacy = {"previous_questions": [opening], "pending_clarification": "هل تقصد أن رأس المال المتاح لك هو 1000 جنيه؟"}
        changed = ask("قصدي رأس المال 2000 جنيه", legacy)
        assert "2,000" in changed["blocks"][0]["text"]
        assert "1000" not in changed["context_update"]["previous_questions"][-1]
        legacy["previous_questions"].append(confirm)
        assert ask("ايوه", legacy)["route"] == "opening_budget"


@pytest.mark.parametrize("growth", [True, False])
def test_imf_projection_reads_the_exact_series_and_country(database, growth):
    requests = []
    series = "NGDP_RPCH" if growth else "NGDPD"
    unit = "Annual percent change" if growth else "Billions of U.S. dollars"

    def provider(request):
        assert request.url.host == "www.imf.org" and request.method == "GET"
        assert not request.url.query and "authorization" not in request.headers
        requests.append(request.url.path)
        if request.url.path.endswith("/indicators"):
            return httpx.Response(200, json={"indicators": {series: {
                "source": "World Economic Outlook (April 2026)", "unit": unit, "dataset": "WEO",
            }}})
        assert request.url.path.endswith(f"/{series}/EGY")
        return httpx.Response(200, json={"values": {series: {
            "EGY": {"2091": 2.75, "2090": 143}, "TUN": {"2091": 123},
        }}})

    app = create_app(settings=Settings(provider="ollama", model="qwen3.5:9b", web_search="exa"), retriever=TestLibrary(database),
                     transport=httpx.MockTransport(provider))
    with TestClient(app, base_url="http://localhost") as client:
        question = ("توقع صندوق النقد الدولي لنمو الناتج المحلي لمصر ٢٠٩١" if growth else
                    "بس محتاج اعرف الناتج المحلي لمصر المتوقع 2091 هيبقي كام بناء علي اخر اقرار من صندوق النقد الدولي")
        result = client.post("/api/chat", json={"question": question}).json()
        assert len(requests) == 2
        assert result["web_search"] == {"provider": "imf", "status": "answered"}
        assert result["sources"][0]["url"].endswith(f"/{series}/EGY")
        text = result["blocks"][0]["text"]
        assert ("2.75%" if growth else "2.75 مليار دولار") in text
        assert "April 2026" in text and "2091" in text


def test_imf_does_not_substitute_other_metrics_or_expose_private_data():
    from rag.web_search import imf_gdp_request

    for query in ("IMF GDP per capita Egypt 2091", "IMF debt to GDP Egypt 2091",
                  "IMF GDP Egypt 2091 and 2092", "IMF GDP Egypt 2091 my company sales",
                  "IMF Egypt GDP in 2019", "IMF GDP forecast 2091", "IMF GDP growth 2091 Egypt Tunisia",
                  "صندوق النقد توقع الناتج المحلي لمصر سنة ٢٠٩١ بالجنيه"):
        assert imf_gdp_request(query) is None


def test_exa_dates_survive_sse_and_invalid_dates_are_not_presented():
    from rag.web_search import _exa_results, _records

    text = ("Title: Test\r\nURL: https://example.org/report\r\nPublished: 2024-10-28T23:00:00-05:00\r\n"
            "Highlights: Report excerpt")
    message = {"id": 1, "result": {"content": [{"type": "text", "text": text}]}}
    items = _exa_results("data: " + json.dumps(message) + "\n\n", "text/event-stream")
    assert _records(items)[0]["published"] == "2024-10-28"
    items[0]["published"] = "2024-02-31"
    assert _records(items)[0]["published"] is None
