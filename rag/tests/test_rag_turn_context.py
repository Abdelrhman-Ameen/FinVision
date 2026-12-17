"""Regression tests for context isolation and scope-preserving observation lookup."""

import asyncio
import json

from rag.cash_plan import FINANCIAL_GOAL_PROMPT
from rag.indicators import named_countries, observation_pairs
from rag.turn_context import ResolvedTurn, resolve_turn, valid_followup
from rag.web_search import decide_web, event_sources


def resolve(message, history, pending=""):
    # These cases are resolved without attempting a model call.
    return asyncio.run(resolve_turn(None, message, history, pending, semantic=True))


def test_recognizes_bilingual_economies_outside_the_original_index():
    assert named_countries("Inflation in Poland, Thailand and South Korea") == ["POL", "THA", "KOR"]
    assert named_countries("نمو الاقتصاد في بولندا والفلبين") == ["POL", "PHL"]


def test_keeps_country_year_pairs_without_a_cross_product():
    text = "Compare inflation in Chile in 2019 and Peru in 2023."
    assert observation_pairs(text, ["CHL", "PER"], ["2019", "2023"]) == [("CHL", "2019"), ("PER", "2023")]


def test_clarification_reply_uses_original_scope():
    turn = resolve("GDP growth", ["Compare Senegal and Kenya for 2018"], "Which indicator should I compare?")
    assert turn.state == "followup"
    assert named_countries(turn.question) == ["SEN", "KEN"]
    assert "2018" in turn.question


def test_does_not_accept_new_entities_or_a_changed_current_date():
    first = "Growth in Kenya in 2020"
    assert valid_followup("Growth in Kenya in 2021", "2021 instead", first)
    assert not valid_followup("Growth in Ghana in 2021", "2021 instead", first)
    assert not valid_followup("Growth in Kenya in 2022", "2021 instead", first)


def test_keeps_independent_measurements_separately_scoped():
    turn = resolve(
        "In 2021? And what was Peru's inflation that year?",
        ["What was GDP growth in Chile in 2020?"],
    )
    assert len(turn.observations) == 2
    assert [named_countries(question) for question in turn.observations] == [["CHL"], ["PER"]]
    assert all("2021" in question and "2020" not in question for question in turn.observations)


def test_repeated_web_command_preserves_subject_for_privacy_policy():
    topic = "My company's revenue is EGP 73,000. How much can I spend?"
    turn = resolve("Search the web for that", [topic])
    assert turn.explicit_web and turn.question == topic and turn.prior == (topic,)
    assert turn.context_update([topic], "")["previous_questions"] == [topic]


def test_financial_followups_keep_original_user_inputs():
    history = ["My revenue is 500 and total expenses are 400."]
    turn = ResolvedTurn("Use 550 revenue and 400 expenses", False, "followup", tuple(history))
    assert turn.context_update(history, "", raw="550 for revenue")["previous_questions"] == [*history, "550 for revenue"]


def test_explicit_correction_does_not_save_the_assistants_question():
    class Planner:
        async def structured(self, *_):
            return json.dumps({"action": "followup", "parent": 1, "question": pending, "clarification": ""})

    original = "Are companies in Morocco worth looking at?"
    pending = "Do you mean the rural market or the urban market?"
    correction = "I mean the rural market."
    turn = asyncio.run(resolve_turn(Planner(), correction, [original], pending, semantic=True))
    assert turn.state == "followup"
    assert turn.question == f"{original}\n{correction}"
    assert turn.context_update([original], "")["previous_questions"] == [turn.question]


def test_event_followups_keep_the_user_supplied_date_and_publisher_across_turns():
    original = "في بيان هيئة قناة السويس يوم ١٠ فبراير ٢٠٢٦، كام سفينة استفادت من الحوافز؟"
    turn = resolve("طب، دور على النت وقولي الحوافز جابت إيراد قد إيه حسب نفس البيان؟", [original])
    assert turn.explicit_web
    assert turn.event_reference == original
    assert turn.question.startswith("الحوافز جابت إيراد قد إيه")
    history = turn.context_update([original], "")["previous_questions"]
    next_turn = resolve("والحمولة كانت قد إيه حسب البيان ده؟", history)
    assert next_turn.event_reference == original
    assert next_turn.question.count("١٠ فبراير ٢٠٢٦") == 1
    assert "هيئة قناة السويس" in next_turn.question
    assert "إيراد" not in next_turn.question


def test_anchored_web_search_keeps_scope_after_the_privacy_check():
    original = "تقرير الجهاز القومي لتنظيم الاتصالات عن استخدام الإنترنت في رمضان 2024"
    turn = resolve("ابحث على الويب عن استخدام الإنترنت الثابت في نفس التقرير؟", [original])
    decision = asyncio.run(decide_web(None, turn.question, [], "EGY",
                                      event_reference=turn.event_reference, explicit=True))
    assert decision.action == "search_public"
    assert original in decision.query
    private = asyncio.run(decide_web(None, turn.question, [], "EGY",
                                     event_reference=turn.event_reference, explicit=True,
                                     privacy_context=["مبيعات شركتي الأسبوع ده"]))
    assert private.action == "private"
    assert not private.query


def test_web_followup_shortens_an_earlier_request_without_dropping_its_source():
    source = "تقرير الجهاز القومي لتنظيم الاتصالات عن استخدام الإنترنت في رمضان 2024"
    original = source + ". محتاج كمان أعرف استخدام الإنترنت على الموبايل زاد بنسبة كام بالمقارنة بنفس فترة القياس السنة اللي فاتت."
    turn = resolve("دور على النت عن تغير استخدام الإنترنت الثابت في نفس التقرير؟", [original])
    decision = asyncio.run(decide_web(None, turn.question, [], "EGY",
                                      event_reference=turn.event_reference, explicit=True))
    assert decision.action == "search_public"
    assert source in decision.query
    assert "الإنترنت الثابت" in decision.query
    assert "الموبايل" not in decision.query
    assert "الموبايل" in turn.question


def test_same_announcement_excludes_sources_that_report_only_another_date():
    reference = "إعلان الجهاز المركزي للتعبئة العامة والإحصاء يوم ٥ أبريل ٢٠٢٥"
    other = {"published": "2025-08-16", "text": "من 2 نوفمبر 2024 إلى 16 أغسطس 2025."}
    same = {"published": "2025-04-06", "text": "The statistical agency announced the number on April 5, 2025."}
    assert event_sources([other, same], reference) == [same]


def test_context_discards_clarifications_that_echo_user_requests():
    first = "أختار أنهي عرض؟"
    current = "سعر الأول أقل بس."

    class EchoPlanner:
        async def structured(self, *_):
            return json.dumps({"action": "clarify", "parent": 1, "question": "", "clarification": first})

    turn = asyncio.run(resolve_turn(EchoPlanner(), current, [first], "", semantic=True))
    assert not turn.clarification
    assert turn.question == current


def test_calculation_goal_keeps_the_financial_input_already_supplied():
    financial_input = "مصروفاتي 10 الاف دولار"
    question = "لو إيرادي 15 ألف دولار يبقى صافي الإيراد بعد المصروفات كام؟"
    turn = resolve(question, [financial_input], FINANCIAL_GOAL_PROMPT)
    assert turn.question == question
    assert turn.prior == (financial_input,)
    assert not turn.clarification
