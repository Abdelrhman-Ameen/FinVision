import asyncio
from decimal import Decimal
import json

from rag.financial_scenarios import (
    CashEvent, CashLeg, CashTimeline, Channels, Quote, calculate_scenarios, channel_result, extraction_schema, timeline_result,
)
from rag.evidence_guard import check_block, publication_reference
from rag.generation import AnswerBlock
from rag.planner import execute, plan_question, requested_public_research
from rag.turn_context import resolve_turn
from rag.web_search import official_policy_decision, public_context_lookup, public_research_query


def test_commissions_and_channel_fees_are_weighted_from_quoted_operands():
    values = ((290, "EGP"), (155, "EGP"), (12, "%"), (15, "EGP"), (7, "EGP"), (23000, "EGP"), (60, "%"))
    quotes = [Quote(Decimal(value), str(value), "", unit) for value, unit in values]
    plan = Channels(price=1, variable_cost=2, platform_commission=3, platform_fee=4,
                    direct_fee=5, fixed_cost=6, direct_share=7)
    fields = extraction_schema(Channels, quotes)["properties"]
    assert fields["platform_commission"]["enum"] == [3, 7]
    assert fields["price"]["enum"] == [1, 2, 4, 5, 6]
    result = channel_result(plan, quotes)
    assert "270 وحدة" in result and "208 وحدة" in result
    assert "85.2 جنيه" in result and "110.88 جنيه" in result


def test_cash_timeline_respects_stated_months_and_explicit_payment_scope():
    values = (76000, 52000, 61000, 26000, 14000, 10000, 45000)
    quotes = [Quote(Decimal(value), str(value), "", "EGP") for value in values]
    quotes[4] = Quote(Decimal(14000), "14 ألف", "بند 14 ألف جوه مدفوعات اكتوبر", "EGP")
    plan = CashTimeline(opening=1, receipts_per_month=2, payments_per_month=3, minimum_balance=7,
                        start_month=1, end_month=4, scenarios=[[1], [1, 2]], events=[
                            CashEvent(flow="payment", original_month=8, original_amount=4,
                                      replacements=[CashLeg(new_month=10, replacement_amount=4)]),
                            CashEvent(flow="receipt", original_month=10, original_amount=5,
                                      replacements=[CashLeg(new_month=7, replacement_amount=6)]),
                        ])
    answer = timeline_result(plan, quotes, "كل شهر من يوليو لاكتوبر. دفعة اغسطس تتحرك لاكتوبر.")
    assert "يوليو 67,000، أغسطس 84,000، سبتمبر 75,000، أكتوبر 40,000" in answer
    assert "أقل دفعة تمويل 1,000 جنيه وتدخل في أكتوبر" in answer


def test_cash_splits_apply_all_quoted_legs_and_exclude_pasted_answer():
    question = (
        "رصيد المحطة أول مايو 80 ألف جنيه. من مايو لأغسطس كل شهر تحصيل 46 ألف ومدفوعات 52 ألف. "
        "فيه مستحق 24 ألف ضمن تحصيل مايو، العميل هيدفع منه 4 آلاف في مايو و7 آلاف في يونيو و13 ألف في أغسطس. "
        "عندي مبلغ 20 ألف ضمن مدفوعات يوليو، هنلغيه وندفع بدله 9 آلاف في يونيو و8 آلاف في أغسطس. "
        "احسب رصيد آخر كل شهر لو غيرنا التحصيل بس، ولو غيرنا التحصيل والمدفوعات مع بعض. حد الأمان 60 ألف.\n"
        "الناتج الصح للمراجعة\nمايو 999 ألف."
    )

    class Extractor:
        async def structured(self, instructions, data, schema):
            payload = json.loads(data)
            assert "999" not in payload["question"]
            assert len(payload["quotes"]) == 11
            assert [len(event["replacements"]) for event in payload["confirmed_events"]] == [3, 2]
            assert set(schema["properties"]) == {"scenarios"}
            return '{"scenarios": [[1], [1, 2]]}'

    result = asyncio.run(calculate_scenarios(Extractor(), question))
    assert "مايو 54,000، يونيو 55,000، يوليو 49,000، أغسطس 56,000" in result.text
    assert "مايو 54,000، يونيو 46,000، يوليو 60,000، أغسطس 59,000" in result.text
    assert "11,000 جنيه وتدخل في مايو" in result.text
    assert "14,000 جنيه وتدخل في مايو" in result.text
    incomplete = asyncio.run(calculate_scenarios(Extractor(), question.replace("13 ألف", "12 ألف")))
    assert not incomplete.text and incomplete.followup


def test_break_even_followup_updates_one_cost_without_reasking_other_inputs():
    original = "هأجر العدة بـ320 جنيه لكل يوم تأجير وتشغيلها 125 جنيه لكل يوم تأجير. المصاريف الثابتة 21000 جنيه شهريًا. كام يوم تأجير للتعادل؟"
    correction = "ولو تكلفة التشغيل بقت 160 جنيه لكل يوم تأجير، على نفس سعر التأجير والمصاريف الثابتة، أعيد الحسبة؟"
    turn = asyncio.run(resolve_turn(None, correction, [original], "", semantic=True))
    assert turn.prior == (original,)
    plan, amounts = asyncio.run(plan_question(None, correction, list(turn.prior)))
    answer, clarification = execute(plan, amounts, correction)
    assert "132" in answer and not clarification


def test_explicit_public_search_keeps_only_public_research_clause():
    assert public_research_query("شوف دراسة مصرية عن فاقد الفراولة، وقولي أختبر السعر إزاي") == (
        "شوف دراسة مصرية عن فاقد الفراولة"
    )
    assert not public_research_query("دور على بيانات مبيعاتي في 2025")
    assert not public_research_query("ابحث عن مصدر يذكر فاتورة 91223 جنيه")


def test_scope_guard_checks_global_measures_in_their_own_sentences():
    sources = [{"origin": "web", "text": "Egypt's central bank raised the official rate. "
                "The overnight lending rate reached 21.0 percent. "
                "Globally, 200 million people were affected by an unrelated change."}]
    local = AnswerBlock(text="سعر الإقراض في مصر وصل 21%.", citations=[1])
    mislabeled = AnswerBlock(text="التغيير أثر على 200 مليون شخص في مصر.", citations=[1])
    assert check_block(local, sources, "Egypt lending rate", "EGY", True)
    assert not check_block(mislabeled, sources, "Egypt population", "EGY", True)


def test_public_fact_and_practical_pilot_remain_separate():
    research, pilot = requested_public_research(
        "دور على دراسة عن نقل الأدوية، وقولي أعمل تجربة أعرف بيها العملاء هيدفعوا ولا لأ."
    )
    assert research == "دور على دراسة عن نقل الأدوية"
    assert pilot.startswith("وقولي أعمل تجربة")


def test_latest_official_decision_uses_release_date_and_lending_rate():
    older = {"title": "MPC Press Release 7 January 2025",
             "text": "The MPC decided to keep its key policy rates unchanged."}
    release = {"title": "MPC Press Release 18 February 2025",
               "text": "The MPC decided to cut key policy rates by 50 basis points. "
                       "The overnight deposit rate, overnight lending rate, and the rate of the main operation "
                       "were cut to 12.5 percent, 13.5 percent, and 13 percent, respectively."}
    from datetime import date
    assert official_policy_decision([older, release], True, today=date(2025, 8, 1)) is None
    text, source = official_policy_decision([older, release], True, today=date(2025, 2, 20))
    assert source is release
    assert all(part in text for part in ("18 فبراير 2025", "خفضت", "50 نقطة أساس", "13.5٪"))


def test_relevant_doi_fallback_reports_metadata_without_assuming_results():
    paper = {"title": "Transport Temperatures in Egyptian Dairy Delivery",
             "source": "https://doi.org/10.5555/example", "published": "2025-07-01",
             "text": "A simulated dairy distribution route in Egypt."}
    request = "دور على دراسة مصرية عن درجات الحرارة أثناء نقل الألبان"
    draft = publication_reference(request, "Egyptian dairy delivery transport temperatures", [paper], True)
    assert draft.blocks[0].citations == [1] and "2025" in draft.blocks[0].text
    assert draft.status == "partial"
    assert not publication_reference(request.replace("مصرية", "أردنية"),
                                     "Jordan dairy delivery transport temperatures", [paper], True)


def test_explicit_public_policy_lookup_uses_the_official_topic_without_company_guidance():
    topic = public_context_lookup("سيرش على النت عن آخر بيان للجنة السياسة النقدية من البنك المركزي المصري",
                                  "EGY", independent_analysis=True, include_guidance=False)
    assert topic and topic.policy_release and topic.domains == ("cbe.org.eg",)
    assert not topic.guidance
