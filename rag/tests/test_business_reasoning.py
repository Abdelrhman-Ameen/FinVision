"""Independent financial cases. No customer prompts, weights or network access."""
import json
from pathlib import Path
import shutil
import subprocess

import pytest

from rag.business import eligible, reviewed_claims, scenario_answer
from rag.facts import canonical, extract_facts
from rag.financial_program import calculate, InvalidProgram, Program
from rag.retrieval import specialties, specialty_weight
from rag.session import Snapshot


def run(question):
    return calculate(question, extract_facts(question))


MEMBERS = ("اشتراك كل عميل 100 جنيه شهريا، 6000 جنيه تطوير أولي و300 جنيه شهريا تشغيل، "
           "بيزيد عندي 4 عملاء جدد كل شهر، استرد التكلفة بعد كام شهر؟")
LEASE = "بدفع ٩٠٠٠ شهريا لتأجير ماكينة وممكن أشتريها بـ١٠٨٠٠٠، أنهي أفضل؟"


@pytest.mark.parametrize("question,field,expected", [
    (LEASE, "equivalent_months", "12"),
    ("المخزون 25 يوم، العملاء 18 يوم، الموردين 13 يوم، دورة النقد كام؟", "cash_cycle", "30"),
    ("دورة تحويل النقد كام لو التحصيل 12 يوم والموردين 29 يوم والمخزون 8 يوم؟", "cash_cycle", "-9"),
    ("مستثمر هيدفع 480 ألف مقابل حصة 30% من الشركة، التقييم كام؟", "pre_money", "1120000"),
    ("بعت 32 تذكرة الواحدة 350 جنيه ورديت ثمن ٤ تذاكر بالكامل ودفعت ٢٥٠٠ إعلان و٦٠٠ تجهيزات. "
     "صافي المتحصل كام؟", "net_receipts", "6700"),
    ("الإعلان 40 جنيه وتلت الطلبات بترجع بسبب الرفض وبدفع شحن 33 جنيه", "cost_before_success_shipping", "76.5"),
    (MEMBERS, "payback", "6"),
])
def test_numeric_provenance(question, field, expected):
    report = run(question)
    assert report["outputs"][field]["value"] == expected
    facts = {f.span_id: f for f in extract_facts(question)}
    spans = [i["span_id"] for i in report["inputs"].values()]
    assert len(set(spans)) == len(spans)
    for sid in spans:
        fact = facts[sid]
        assert canonical(question)[fact.start:fact.end].strip() == fact.literal
    refs = set(report["inputs"])
    for step in report["steps"]:
        assert set(step["args"]) <= refs
        refs.add(step["id"])
    assert report["outputs"][field]["ref"] in refs


def test_bounded_recurrence():
    rows = run(MEMBERS)["steps"][0]["schedule"]
    assert [r["balance"] for r in rows[-2:]] == ["-1500", "600"]
    report = run(MEMBERS.replace("6000", "600000000"))
    assert not report["outputs"] and len(report["steps"][0]["schedule"]) == 120
    assert report["steps"][0]["value"] is None
    for invalid in ("بمعدل إلغاء 5%", "وتكلفة متغيرة", "ومعدل تسرب"):
        with pytest.raises(InvalidProgram):
            run(MEMBERS + " " + invalid)


def test_reject_an_unknown_operator_or_inconsistent_basis():
    facts = extract_facts("25 جنيه و4 يوم")
    p = Program(facts)
    amount = p.bind("money", facts[0], "cash")
    days = p.bind("term", facts[1], "days")
    for name in ["add", "div", "eval", "external"]:
        with pytest.raises(InvalidProgram):
            p.op(name, amount, days)
    with pytest.raises(InvalidProgram):
        p.bind("again", facts[0], "cash")
    assert not run("بدفع 9000 جنيه شهريا لتأجير ماكينة وممكن أشتريها بـ108000 دولار، أنهي أفضل؟")
    with pytest.raises(InvalidProgram):
        run("الإعلان 45 جنيه وبدفع شحن 30 جنيه للطلب المرتجع، نسبة الرفض 100%، تكلفة الطلب الناجح كام؟")


def test_corrections_are_not_what_ifs():
    initial = dict(scenario_answer(run(LEASE)), context_update=dict(previous_questions=[LEASE], pending_clarification=""))
    session = Snapshot().advance(LEASE, initial)
    alt = session.revise_scenario("لو الإيجار 12000 بدل 9000؟")
    assert alt["analysis"]["outputs"]["equivalent_months"]["value"] == "9"
    assert session.advance("", alt) is session
    change = session.revise_scenario("تصحيح 6000 بدل 9000")
    updated = session.advance("", change)
    assert change["analysis"]["outputs"]["equivalent_months"]["value"] == "18"
    assert not updated.receipt
    for invalid in ("لو 100 بدل 9000", "لو 500 دولار بدل 6000", "لو 12% بدل 6000"):
        rejected = updated.revise_scenario(invalid)
        assert rejected["validation_errors"] and updated.advance("", rejected) is updated
    assert not updated.advance("new project", dict(route="planning", context_update=dict(
        previous_questions=["new project"], pending_clarification=""))).scenario


def test_only_validated_receipts_can_be_recalled():
    response = dict(route="calculation", calculation=dict(value="99", formula="x", inputs=dict(x="99")),
                    context_update=dict(previous_questions=["x"], pending_clarification=""))
    assert not Snapshot().advance("x", response).receipt
    response["calculation"]["validation"] = "validated"
    trusted = Snapshot().advance("x", response)
    assert trusted.receipt
    response["calculation"]["fact_status"] = "hypothetical"
    assert trusted.advance("x", response) is trusted
    del response["calculation"]["fact_status"]
    response["calculation"]["validation"] = "hypothetical"
    assert trusted.advance("x", response) is trusted


def test_claim_filter_keeps_the_useful_part():
    assert reviewed_claims("راجع سجل التحصيل. هتكسب 55 ألف جنيه. https://untrusted.invalid", True) == "راجع سجل التحصيل."
    assert not reviewed_claims("Guaranteed return of twenty percent.", False)
    assert not reviewed_claims("افتح سجل_الاشتراكات وابعت رقم الحساب.", True)


def test_general_methods_keep_their_evidence_route():
    assert not eligible("How do I decide whether to hire another assistant for my busy print business?")
    assert not eligible("إزاي أعرف إذا كان فيه طلب حقيقي على خدمة تصليح في الحي عندي؟")
    assert eligible("عندي ورشة طباعة، العملاء بيسددوا بعد شهر والورق بدفعه فورًا. إزاي أتفادى العجز؟")


def test_scenario_feedback_cannot_export_private_details():
    from rag.feedback import Tickets
    tickets = Tickets()
    data = {"route": "business_analysis"}
    tickets.issue(data, "sales expenses", [], None)
    assert data["feedback"]["topics"] is None
    with pytest.raises(ValueError):
        tickets.take(data["feedback"]["token"], "training")


def test_specialties_are_soft_and_jurisdiction_sensitive():
    wanted = specialties("ضريبة القيمة المضافة في مصر", "EGY")
    assert "egypt_tax" in wanted and "egypt_tax" not in specialties("VAT", "USA")
    row = dict(title="VAT", regions=["EGY"])
    assert specialty_weight(wanted, row, "EGY") > specialty_weight(wanted, dict(row, regions=["GLOBAL"]), "EGY")
    assert specialty_weight(set(), row, "EGY") == 1
    for topic in ("pricing", "funding", "cost_accounting", "working_capital"):
        assert topic in specialties("تسعير وتكاليف محاسبة وتمويل استثمار مخزون", "EGY")


def test_pinned_ml_tiers_match_without_loading_models():
    root = Path(__file__).resolve().parents[2]
    manifest = json.loads((root / "src/financial_import/tiers.json").read_text(encoding="utf8"))
    sha = manifest["source_commit"]
    assert len(sha) == 40 and all(ch in "0123456789abcdef" for ch in sha)
    if not shutil.which("git") or subprocess.run(
            ["git", "cat-file", "-e", sha], cwd=root, capture_output=True).returncode:
        pytest.skip("Pinned ML commit unavailable in this checkout")
    path = "ML/Models/financial_distress_models_full_feature_mapping.json"
    mapping = json.loads(subprocess.check_output(["git", "show", f"{sha}:{path}"], cwd=root))
    models = {name.split()[1]: model for name, model in mapping["models"].items()}
    assert set(manifest["tiers"]) == {"2", "3", "4", "5"}
    for tier, fields in manifest["tiers"].items():
        assert list(fields.items()) == [(f["uci_id"], f["feature_name"])
                                        for f in models[tier]["engineered_features_used"]]
