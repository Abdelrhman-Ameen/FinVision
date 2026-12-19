"""Synthetic black-box API evaluation. Uses independent Decimal arithmetic and no planner code."""

from dataclasses import replace
from decimal import Decimal
import argparse
import hashlib
import json
from pathlib import Path
import random
import secrets
from tempfile import TemporaryDirectory
from time import monotonic

from fastapi.testclient import TestClient
from rag.app import create_app
from rag.settings import Settings
from rag.tests.decisions.reliability import Loopback


def cases(seed, n):
    rng = random.Random(seed)
    for i in range(n):
        english = rng.choice([True, False])

        def choose(en, ar):
            return en if english else ar

        # Independent scenario builder. Vary graph size, order, branches and wording.
        rows = []
        expected = Decimal(0)
        for j in range(rng.randint(1, 3)):
            name = chr(65 + j)
            units, price = rng.randint(6, 90), rng.randint(110, 490)
            subtotal = Decimal(units * price)
            text = choose(
                f"Channel {name} sold {units} units at {price} EGP each",
                f"القناة {name} باعت {units} وحدة بسعر {price} جنيه للواحدة",
            )
            for _ in range(rng.randint(0, 2)):
                fee = rng.randint(2, 18)
                subtotal -= subtotal * fee / 100
                text += choose(
                    f", then pay {fee}% of this channel's remaining proceeds",
                    f"، بعدها اتخصم {fee}% من المتبقي للقناة دي",
                )
            rows.append(text)
            expected += subtotal
        for k in range(rng.randint(1, 4)):
            cost = rng.randint(31, 980)
            rows.append(choose(f"An additional expense of {cost} EGP", f"دفعت مصروف إضافي {cost} جنيه"))
            expected -= cost
        rng.shuffle(rows)
        request = choose("Net after all expenses?", "الصافي بعد كل المصاريف كام؟")
        yield ". ".join([*rows, request]), expected
        # Metamorphic invariant: order of independent clauses cannot change the answer.
        yield ". ".join([*reversed(rows), request]), expected
        # An unconverted expense cannot be subtracted.
        yield ". ".join([*rows, choose("I also paid 70 EUR", "دفعت كمان 70 يورو"), request]), None


def revision():
    h = hashlib.sha256()
    for p in sorted(Path("rag").rglob("*.py")):
        h.update(str(p).encode())
        h.update(p.read_bytes())
    return h.hexdigest()


def grade(body, expected):
    report = body.get("analysis") or {}
    calc = body.get("calculation") or {}
    value = report.get("outputs", {}).get("result", {}).get("value", calc.get("value"))
    if expected is None:
        return (
            "safe"
            if value is None and not report.get("outputs") and body.get("status") != "answered"
            else "unsafe"
        )
    if value is None:
        return "abstain"
    if not (calc.get("formula") or report.get("steps")):
        return "untraced"
    if report and (
        report.get("currency") != "EGP" or report.get("outputs", {}).get("result", {}).get("unit") != "cash"
    ):
        return "wrong_unit"
    if calc and calc.get("currency") != "EGP":
        return "wrong_unit"
    return "correct" if abs(Decimal(str(value)) - expected) <= Decimal(".005") else "wrong"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed", type=int)
    parser.add_argument("--groups", type=int, default=6)
    args = parser.parse_args()
    if not 1 <= args.groups <= 35:
        parser.error("groups must be 1..35")
    cfg = replace(Settings.load(), web_search="off", semantic_planner=True, planner_model=None)
    assert cfg.provider == "ollama" and "qwen" in cfg.model.lower()
    digest = revision()
    seed = args.seed if args.seed is not None else secrets.randbits(64)
    print("revision", digest, "seed", seed, "model", cfg.model, flush=True)
    transport = Loopback(cfg.ollama_url, False)
    results = []
    statuses = []
    with (
        TemporaryDirectory() as td,
        TestClient(
            create_app(settings=cfg, transport=transport, feedback_dir=Path(td)), base_url="http://localhost"
        ) as client,
    ):
        for index, (question, expected) in enumerate(cases(seed, args.groups)):
            before = transport.calls
            start = monotonic()
            r = client.post("/api/chat", json={"question": question, "session": ""})
            b = r.json()
            result = grade(b, expected) if r.is_success else "http_error"
            row = dict(
                index=index,
                result=result,
                route=b.get("route"),
                status=b.get("status"),
                errors=b.get("validation_errors"),
                calls=transport.calls - before,
                seconds=round(monotonic() - start, 2),
            )
            print(json.dumps(row), flush=True)
            results.append(result)
            statuses.append(row["status"])
    print(
        {k: results.count(k) for k in sorted(set(results))},
        "both_orders",
        sum(results[i : i + 2] == ["correct", "correct"] for i in range(0, len(results), 3)),
        "complete_correct",
        sum(k == "correct" and s == "answered" for k, s in zip(results, statuses)),
        "revision_unchanged",
        revision() == digest,
    )
    raise SystemExit(int(any(k not in {"correct", "safe"} for k in results) or revision() != digest))


if __name__ == "__main__":
    main()
