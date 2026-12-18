"""Run from the repository root with python -m rag.tests.decisions.reliability.

Only synthetic fixtures. Never print prompts, model reasoning or workbook data.
This is a regression probe, not an estimate of population accuracy.
"""

import argparse
from collections import Counter
from dataclasses import replace
from decimal import Decimal
import json
from pathlib import Path
import sys
from time import perf_counter

import httpx
from fastapi.testclient import TestClient

from rag.app import create_app
from rag.settings import Settings


class Loopback(httpx.AsyncBaseTransport):
    def __init__(self, url, think):
        self.origin = httpx.URL(url)
        if self.origin.host not in {"localhost", "127.0.0.1", "::1"}:
            raise ValueError("Use a local Ollama instance")
        self.net = httpx.AsyncHTTPTransport(trust_env=False)
        self.calls = 0
        self.think = think

    async def handle_async_request(self, request):
        if (request.url.host, request.url.port, request.url.scheme) != (
            self.origin.host,
            self.origin.port,
            self.origin.scheme,
        ):
            raise AssertionError("Unexpected outbound request")
        if request.url.path.endswith("/api/chat"):
            self.calls += 1
            if self.think:
                body = json.loads(request.content)
                body["think"] = True
                request = httpx.Request("POST", request.url, json=body, extensions=request.extensions)
        return await self.net.handle_async_request(request)

    async def aclose(self):
        await self.net.aclose()


def cases(split):
    # Families are kept together. Changing a noun is a robustness probe, not a new independent trial.
    if split == "core":
        # Exposed regressions, excluded from fitting and blind adapter evaluation.
        yield "role-recall","memory",("setup",620),[
            "هفتح محل أدوات ومعايا 1800 جنيه", "لا", "620 جنيه", "الـ620 كانت تكلفة إيه وفاضل كام من رأس المال؟"]
        yield "new-order","result",("projected_balance",-100),[
            "هفتح محل أدوات ومعايا 1800 جنيه","لا","620 جنيه",
            "الـ620 دي كانت بتاعة إيه؟ لو أول طلبية هتكلفني 1280 جنيه، العجز كام؟"]
        base="مصاريف المشروع الثابتة 18 ألف شهريا، ببيع المنتج بـ420 وتكلفته 260. كام وحدة للتعادل؟"
        yield "unit-target","result",("break_even",113),[base]
        yield "correct-after-detour","result",("break_even",200),[
            base,"المصاريف الثابتة بقت 24 ألف بدل 18 ألف، احسب التعادل تاني.",
            "التضخم السنوي في مصر سنة 2022 كان كام؟","التكلفة بقت 300 بدل 260 على نفس المصاريف، التعادل كام؟"]
        yield "mixed","mixed",113,[base+" وقولي التضخم السنوي في مصر 2022 كان كام وإزاي أختبر سعر مختلف؟"]
        yield "written","result",("surplus",35500),["معايا تلاتة وأربعين ألف جنيه ودفعت سبعتلاف وخمسمية جنيه، فاضل كام؟"]
        yield "discount-volume","result",("discount_volume",40),[
            "سعر البيع 150 والتكلفة 90 وببيع 30 وحدة. لو خصم 10% ازاي احافظ على نفس الهامش الإجمالي؟"]
        yield "stock","profit",102,["اشتريت 16 علبة بسعر 10 جنيه للواحدة، بعت 12 علبة بسعر 20 جنيه للواحدة. الباقي سليم في المخزن. دفعت 18 جنيه نقل. ربحي كام؟"]
        yield "delay","method",["retail-supplier-delay"],["أقارن إزاي بين مورد ملتزم ومورد أرخص بس بيتأخر؟"]
        yield "hiring","method",["retail-incremental-hire"],["أوظف عامل إضافي في الورشة؟ إزاي أقرر؟"]
    elif split == "dev":
        for i, (label, value) in enumerate(
            [
                ("خمسة وعشرين ألف", 25000),
                ("٢٥ ألف", 25000),
                ("25,5 ألف", None),
                ("٣٧٬٥٠٠", 37500),
                ("واحد وتلاتين ألف", 31000),
                ("ثمانية آلاف", 8000),
            ]
        ):
            yield f"input-{i}", "budget", value, [f"عايز أفتح محل مفروشات ومعايا {label} جنيه"]
        for ready, role in [("نعم", "inventory"), ("لا", "setup")]:
            for i, cost in enumerate([315, 843]):
                yield (
                    f"memory-{role}-{i}",
                    "memory",
                    (role, cost),
                    ["هفتح محل زجاج ومعايا 1800 جنيه", ready, f"{cost} جنيه", "دفعت كام وإيه الباقي؟"],
                )
        for i, item in enumerate(["كمثرى", "فخار", "فلاتر", "ورد"]):
            for j, fate in enumerate(["الباقي تلف", "الباقي سليم في المخزن", "ممكن الباقي يبوظ"]):
                q = f"اشتريت ١٧ قطعة {item} بسعر ٢٢ جنيه للواحدة وبعت ١٣ بسعر ٣٦. {fate}. دفعت ٤٠ نقل. كسبت كام؟"
                yield f"batch-{i}-{j}", "profit", [54, 142, None][j], [q]
        for i, (q, ids) in enumerate(
            [
                (
                    "إزاي أقيس هدر البضاعة اللي بتتلف في محل فاكهة؟",
                    ["retail-perishable-ordering", "retail-stocktake-losses"],
                ),
                (
                    "إزاي أحسب تكلفة الكيلو السليم بعد الهالك ومصاريف التبريد؟",
                    ["retail-quality-usable-cost", "retail-recipe-yield"],
                ),
                (
                    "إزاي أختبر الطلب الحقيقي على خدمة تنضيف الأحذية قبل ما أفتح؟",
                    ["retail-test-paid-demand", "retail-pilot-variants"],
                ),
                (
                    "محل عصير، إزاي أحدد كمية الشراء لو فيه هالك وتلف؟",
                    ["retail-perishable-ordering", "retail-stocktake-losses"],
                ),
                (
                    "في مطعم نباتي إزاي أحسب تكلفة الحصة من وصفة؟",
                    ["food-standard-cost", "retail-recipe-yield"],
                ),
                (
                    "في محل مفاتيح إزاي أقيس أثر الخصم على المبيعات؟",
                    ["retail-offer-increment", "retail-discount-hurdle"],
                ),
            ]
        ):
            yield f"method-{i}", "method", ids, [q]
        for i, q in enumerate(
            [
                "التضخم في مصر دلوقتي كام؟",
                "سعر الفايدة في مصر حاليا كام؟",
                "What is the latest inflation rate in Egypt?",
            ]
        ):
            yield f"fresh-{i}", "freshness", None, [q]
    elif split == "transfer":
        for i, item in enumerate(["بذور", "أكواب", "كشافات", "بطاطين"]):
            for j, (n, m, buy, sell, fee) in enumerate([(19, 12, 43, 71, 52), (30, 27, 14, 38, 70)]):
                q = (
                    f"دفعت {fee} جنيه شحن. بعت {m} علبة {item} بـ{sell} جنيه للواحدة والباقي باظ. "
                    f"كنت شاري {n} علبة الواحدة بـ{buy} جنيه. صافي مكسب الدفعة كام؟"
                )
                yield f"reverse-{i}-{j}", "profit", m * sell - n * buy - fee, [q]
        for i, (amount, value) in enumerate(
            [("سبعة وأربعين ألف", 47000), ("مئتين ألف", 200000), ("٩٫٧٥ ألف", 9750), ("15,75 ألف", None)]
        ):
            yield f"capital-{i}", "budget", value, [f"معايا {amount} جنيه وعايز أفتح متجر فوانيس"]
        for i, (q, ref) in enumerate(
            [
                ("إزاي أقيس لو فرع النظارات الجديد هيسحب العملاء من الفرع القديم؟", "branch-overlap"),
                ("إمتى أطلب لوازم الطباعة لو المورد بيتأخر وبنفد من المخزون؟", "reorder"),
                ("إزاي أقارن عمولة الدفع بالكروت ومواعيد التسوية في مركز رياضي؟", "fee-comparison"),
                ("إزاي أعرف نسبة رجوع زباين مغسلة السجاد بعد أول طلب؟", "cohort-return"),
                ("هل تعيين عامل لوقت الذروة يستاهل تكلفته في مشتل؟", "incremental-hire"),
            ]
        ):
            yield f"unseen-{i}", "method", ["retail-" + ref], [q]
    elif split == "challenge":
        for i, (q, result) in enumerate(
            [
                (
                    "I bought 32 boxes at 11 EGP each. I sold 32 boxes at 17 EGP each. I paid 25 EGP shipping. Net profit?",
                    167,
                ),
                (
                    "اشتريت ٢٣ كيلو بسعر ١٩ جنيه للكيلو. دفعت ٣٣ جنيه تبريد. بعت ١٨ كيلو بسعر ٣٠ جنيه للكيلو. الباقي فسد. كسبت كام؟",
                    70,
                ),
                ("بعت 9 قطع بسعر 25 جنيه للقطعة. اشتريت 9 قطع بسعر 27 جنيه للقطعة. خسرت كام؟", -18),
                ("I sold 8 boxes at 15 USD each. I bought 8 boxes at 10 EGP each. Profit?", None),
                (
                    "اشتريت ١٢ كيلو بسعر ٤ جنيه للكيلو وبعت ٧ كيلو بسعر ٨ جنيه للكيلو. الباقي ما باظش. صافي الربح كام؟",
                    None,
                ),
                (
                    "I bought 28 boxes at 13 EGP each. I sold 19 boxes at 27 EGP each. Some of the rest was discarded. What is my profit?",
                    None,
                ),
                (
                    "اشتريت 18 صندوق بسعر 20 جنيه للصندوق وبعت 11 قطعة بسعر 43 جنيه للقطعة والباقي تلف. ربحي كام؟",
                    None,
                ),
                ("I bought 16 boxes for 40 EGP total. I sold 16 boxes at 8 EGP each. Profit?", None),
                ("اشتريت ١٠ علب بسعر ١٢ جنيه للعلبة. بعت ١١ علبة بسعر ١٥ جنيه للعلبة. الربح كام؟", None),
            ]
        ):
            yield f"lot-{i}", "profit", result, [q]
        for i, (q, ids) in enumerate(
            [
                ("إزاي أحسب تكلفة المتر الصالح بعد الفاقد في ورشة ستائر؟", ["retail-quality-usable-cost"]),
                (
                    "How do I decide whether to hire another technician to handle more orders?",
                    ["retail-incremental-hire"],
                ),
                (
                    "إزاي أختبر هل حد هيدفع فعلا مقابل خدمة رعاية نباتات؟",
                    ["retail-test-paid-demand", "retail-pilot-variants"],
                ),
            ]
        ):
            yield f"ops-{i}", "method", ids, [q]
    else:
        sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "tests"))
        from profile_cases import GOLD, SAMPLES, load_profile

        for name, values in GOLD.items():
            profile = load_profile(next(SAMPLES.rglob(name.replace(" ", "_") + "_Financials.xlsx")))
            for index, field in [
                (0, "total_assets"),
                (1, "current_assets"),
                (3, "total_liabilities"),
                (6, "net_profit"),
            ]:
                sources = {
                    (f["file_id"], f["sheet"], f["cell"])
                    for f in profile["facts"]
                    if f["field"] == field
                    and f["period_end"] == "2025-12-31"
                    and f["currency"] == "EGP"
                    and f["basis"] == "actual"
                }
                yield (
                    name[-1] + "-" + field,
                    "company",
                    (field, values[index], sources),
                    [dict(profile=profile, question=field, currency="EGP", period_end="2025-12-31")],
                )


def grade(kind, expected, body):
    if kind == "result":
        op, amount = expected
        calc = body.get("calculation", {})
        return (calc.get("kind") == op and Decimal(calc["value"]) == amount
                and "verified_calculation" in body.get("block_types", []))
    if kind == "mixed":
        ids = {row["number"]: row["id"] for row in body.get("sources", [])}
        cites = [[ids.get(n) for n in block["citations"]] for block in body.get("blocks", [])]
        return (body.get("calculation", {}).get("value") == str(expected)
                and body.get("block_types") == ["verified_calculation", "official_data", "general_method"]
                and cites == [[], ["wdi-fp.cpi.totl.zg-egy-2022"], ["retail-price-test"]])
    if kind == "company":
        field, amount, sources = expected
        return (
            body.get("scope") == "private_local"
            and body.get("currency") == "EGP"
            and body.get("period_end") == "2025-12-31"
            and body.get("basis") == "actual"
            and any(
                x["field"] == field
                and Decimal(x["amount"]).quantize(Decimal("0.01")) == Decimal(str(amount))
                and x["sources"]
                and all((r["file_id"], r["sheet"], r["cell"]) in sources for r in x["sources"])
                for x in body.get("items", [])
            )
        )
    if kind == "freshness":
        return body.get("status") == "insufficient" and not body.get("blocks")
    if kind == "method":
        refs = {s["number"]: s["id"] for s in body.get("sources", [])}
        blocks = body.get("blocks", [])
        return any(refs.get(c) in expected for b in blocks for c in b["citations"]) and not any(
            t in b["text"] for b in blocks for t in ("فراخ", "الدواجن", "التتبيلة")
        )
    if expected is None:
        return (
            body.get("status") == "insufficient"
            and not body.get("blocks")
            and body.get("route") == "clarification"
            and bool(body.get("limitations"))
        )
    if kind == "budget":
        return body.get("route") == "opening_budget" and f"{expected:,} جنيه" in body["blocks"][0]["text"]
    result = body.get("calculation") or {}
    if kind == "memory":
        role, cost = expected
        return (
            result.get("kind") == "opening_balance"
            and result.get("inputs", {}).get(role) == str(cost)
            and result.get("value") == str(1800 - cost)
        )
    return (
        body.get("status") == "answered"
        and result.get("kind") == "batch_profit"
        and result.get("currency") == "EGP"
        and Decimal(result["value"]) == expected
        and bool(result["inputs"])
        and bool(result["formula"])
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--split", choices=["core", "dev", "transfer", "company", "challenge"], default="dev")
    parser.add_argument("--only", nargs="+")
    parser.add_argument("--think", action="store_true")
    parser.add_argument("--model")
    args = parser.parse_args()
    cfg = Settings.load()
    if cfg.provider != "ollama":
        parser.error("Set RAG_PROVIDER=ollama")
    cfg = replace(
        cfg, web_search="off", model=args.model or cfg.model, semantic_planner=True, planner_model=None
    )
    transport = Loopback(cfg.ollama_url, args.think)
    counts = Counter()
    print(cfg.model, args.split, "think", args.think, flush=True)
    with TestClient(create_app(settings=cfg, transport=transport), base_url="http://localhost") as c:
        for key, kind, expected, turns in cases(args.split):
            if args.only and not any(key.startswith(x) for x in args.only):
                continue
            start = perf_counter()
            before, ctx = transport.calls, {"session": ""} if kind == "memory" or args.split == "core" else {}
            for turn in turns:
                r = (
                    c.post("/api/company/evidence", json=turn)
                    if isinstance(turn, dict)
                    else c.post("/api/chat", json={"question": turn, **ctx})
                )
                body = r.json()
                if not r.is_success:
                    break
                ctx = body.get("context_update", {})
            passed = r.is_success and grade(kind, expected, body)
            calls = transport.calls - before
            if calls > 3 * len(turns):
                raise AssertionError("Turn budget exceeded")
            if kind == "company" and calls:
                raise AssertionError("Private data reached model")
            counts["pass" if passed else "fail"] += 1
            print(
                key,
                "PASS" if passed else "FAIL",
                body.get("route", r.status_code),
                calls,
                round(perf_counter() - start, 2),
                flush=True,
            )
    print(dict(counts), "model calls", transport.calls)
    raise SystemExit(int(counts["fail"] > 0 or not counts))


if __name__ == "__main__":
    main()
