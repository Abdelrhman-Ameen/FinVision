"""Paired, synthetic planner probes. Generate once, print only aggregate results."""

import argparse
from collections import Counter
import hashlib
import json
from random import Random
from time import perf_counter

import httpx

from rag.settings import Settings
from rag.tests.decisions.reliability import Loopback, TestClient, create_app, replace
from rag.transactions import LotLinks, INSTRUCTIONS, clauses


def probes(seed):
    rng = Random(seed)
    for i in range(12):
        n, price, fee = rng.randrange(32, 90), rng.randrange(11, 40), rng.randrange(5, 81)
        qty, sell = n - rng.randint(2, 12), price + rng.randint(1, 40)
        unit = rng.choice(["rolls", "bottles", "pads", "crates", "trays"])
        entries = [
            f"I purchased {n} {unit} at {price} EGP each",
            f"Sold {qty} {unit} at {sell} EGP each",
            f"Handling cost {fee} EGP",
            "The remainder was discarded",
        ]
        if i % 2:
            entries = [
                f"اشتريت {n} عبوة بسعر {price} جنيه للعبوة",
                f"بعت {qty} عبوة بسعر {sell} جنيه للعبوة",
                f"دفعت {fee} جنيه للتعبئة",
                "الباقي كله تلف",
            ]
        order = list(range(4))
        rng.shuffle(order)
        q = ". ".join(entries[k] for k in order) + (". الربح كام؟" if i % 2 else ". Profit?")
        yield q, tuple(order.index(k) + 1 for k in range(4)), qty * sell - n * price - fee


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--model", default="qwen3.5:9b")
    parser.add_argument("--think", action="store_true")
    parser.add_argument("--graph", action="store_true")
    args = parser.parse_args()
    cases = list(probes(args.seed))
    cfg = replace(
        Settings.load(), model=args.model, planner_model=None, semantic_planner=True, web_search="off"
    )
    if cfg.provider != "ollama":
        parser.error("Local Ollama only")
    guard = Loopback(cfg.ollama_url, args.think)
    print(
        hashlib.sha256(json.dumps(cases).encode()).hexdigest(), args.model, args.think, args.graph, flush=True
    )
    totals = Counter()
    with TestClient(create_app(settings=cfg, transport=guard), base_url="http://localhost") as c:
        for q, ids, profit in cases:
            t = perf_counter()
            outcome = "wrong"
            try:
                if args.graph:
                    r = c.post("/api/chat", json={"question": q})
                    d = r.json()
                    calc = d.get("calculation", {})
                    if (
                        calc.get("kind") == "batch_profit"
                        and calc.get("value") == str(profit)
                        and calc.get("currency") == "EGP"
                    ):
                        outcome = "pass"
                    elif not calc:
                        outcome = d.get("route", str(r.status_code))
                else:
                    r = httpx.post(
                        cfg.ollama_url + "/api/chat",
                        json={
                            "model": args.model,
                            "think": args.think,
                            "stream": False,
                            "format": LotLinks.model_json_schema(),
                            "messages": [
                                {"role": "system", "content": INSTRUCTIONS},
                                {
                                    "role": "user",
                                    "content": json.dumps({"clauses": clauses(q)}, ensure_ascii=False),
                                },
                            ],
                            "options": {"num_predict": 1100, "temperature": 0, "num_ctx": 4096},
                        },
                        trust_env=False,
                        timeout=45,
                    )
                    r.raise_for_status()
                    d = r.json()
                    if d.get("done_reason") == "length":
                        outcome = "truncated"
                    else:
                        link = LotLinks.model_validate_json(d["message"]["content"])
                        if (
                            (link.purchase_clause, link.sale_clause, link.expense_clauses, link.stock_clause)
                            == (ids[0], ids[1], [ids[2]], ids[3])
                            and not link.capital_clauses
                            and link.disposition == "discarded"
                            and link.compatible_units
                            and link.pricing == "both_per_unit"
                        ):
                            outcome = "pass"
            except (httpx.HTTPError, ValueError, KeyError):
                outcome = "failed"
            totals[outcome] += 1
            print(outcome, round(perf_counter() - t, 2), flush=True)
    print(dict(totals), flush=True)
    raise SystemExit(int(totals["pass"] != len(cases)))


if __name__ == "__main__":
    main()
