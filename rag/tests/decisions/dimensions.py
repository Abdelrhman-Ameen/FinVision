"""Local end-to-end probes. Synthetic questions, independent oracles and fresh seeds."""

import argparse
from dataclasses import replace
from decimal import Decimal
import random
import secrets
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from collections import Counter

from fastapi.testclient import TestClient
from rag.app import create_app
from rag.settings import Settings
from .composition import revision
from .reliability import Loopback


def cases(seed):
    r = random.Random(seed)
    for _ in range(2):
        n = r.randrange(9, 20)
        used = r.randrange(2, n - 1)
        paid = r.randrange(100, 2000)
        share = r.randrange(2700, 4500)
        index = r.randint(used + 1, n)
        total = paid + share * (n - used)
        yield (
            "period",
            f"Total payments for {n} months are {total} EGP. In the first {used} months combined I paid {paid} EGP. Spread the rest equally monthly. How much is due in month {index}?",
            share,
            "EGP",
        )
        mass, loss, price = r.randrange(105, 390), r.randrange(3, 28), r.randrange(29, 92)
        yield (
            "measure",
            f"Starting quantity {mass} liters. Processing removes {loss}% of the volume. I sell what remains at {price} EGP per liter. Total revenue?",
            Decimal(mass * price * (100 - loss)) / 100,
            "EGP",
        )
        gross, a, b = r.randrange(45000, 116000), r.randrange(6, 20), r.randrange(22, 49)
        x = f"الإيراد {gross} جنيه"
        y = f"عمولتي {a}% من الإيراد"
        z = f"نصيب الموزع {b}% من عمولتي"
        for lines in [(x, y, z), (z, y, x)]:
            yield (
                "nested",
                "، ".join(lines) + "، احسب نصيب الموزع بالجنيه؟",
                Decimal(gross * a * b) / 10000,
                "EGP",
            )
        sale, cost, fee = r.sample(range(100, 740), 3)
        yield (
            "currency",
            f"Revenue £{sale}, parts {cost} GBP, overhead £{fee}. Net profit in GBP?",
            sale - cost - fee,
            "GBP",
        )
        yield (
            "repeated",
            f"دخلت {sale + 2 * fee} جنيه، دفعت للمورد {fee} جنيه وللنقل {fee} جنيه. صافي الربح كام؟",
            sale,
            "EGP",
        )
        yield "reject_fx", f"إيرادات {sale} جنيه إسترليني ومصاريف {cost} جنيه مصري. الصافي كام؟", None, None


def grade(b, target, unit):
    a = b.get("analysis") or {}
    c = b.get("calculation") or {}
    result = a.get("outputs", {}).get("result", {})
    v = result.get("value", c.get("value"))
    if target is None:
        return (
            "rejected"
            if v is None
            and not a.get("outputs")
            and b.get("status") == "insufficient"
            and "currency" in b.get("validation_errors", [])
            else "unconfirmed_rejection"
            if not v and not a.get("outputs")
            else "unsafe"
        )
    if v is None:
        return "abstain"
    if (
        not (a.get("steps") or c.get("formula"))
        or a.get("currency", c.get("currency")) != unit
        or result
        and result.get("unit") != "cash"
        or abs(Decimal(str(v)) - target) > Decimal(".005")
    ):
        return "wrong_or_untraced"
    return "complete" if b.get("status") == "answered" else "partial"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed", type=int)
    args = parser.parse_args()
    digest = revision()
    seed = secrets.randbits(64) if args.seed is None else args.seed
    settings = replace(Settings.load(), web_search="off", semantic_planner=True, planner_model=None)
    assert settings.provider == "ollama" and "qwen" in settings.model.lower()
    print(digest, settings.model, seed, flush=True)
    transport = Loopback(settings.ollama_url, False)
    scores = Counter()
    with (
        TemporaryDirectory() as td,
        TestClient(
            create_app(settings=settings, transport=transport, feedback_dir=Path(td)),
            base_url="http://localhost",
        ) as c,
    ):
        for i, (family, q, target, unit) in enumerate(cases(seed)):
            t = monotonic()
            calls = transport.calls
            response = c.post("/api/chat", json=dict(question=q, session=""))
            b = response.json()
            label = grade(b, target, unit) if response.is_success else "http_error"
            scores[label] += 1
            print(
                i,
                family,
                label,
                b.get("validation_errors"),
                transport.calls - calls,
                round(monotonic() - t, 2),
                flush=True,
            )
    print(dict(scores), "unchanged", digest == revision())
    raise SystemExit(int(digest != revision() or bool(set(scores) - {"complete", "rejected"})))


if __name__ == "__main__":
    main()
