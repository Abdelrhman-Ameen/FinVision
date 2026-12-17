from audit import generate
from trial import brute, replay, solve
from collections import Counter
from random import Random
from time import perf_counter
from statistics import median


def score(n=2000, seed=943050):
    full = Counter()
    examples = []
    overall = []
    rng = Random(seed)
    for mode in ["diff", "cluster", "same", "full", "early", "back", "late"]:
        ct = Counter()
        for _ in range(n):
            c = generate(rng, mode=mode)
            start = perf_counter()
            gap, plans, path = solve(c)
            overall.append((perf_counter() - start) * 1000)
            ct["total"] += 1
            assert gap == brute(c)
            if not gap:
                ct["safe"] += 1
                continue
            ct["breach"] += 1
            close = c[0] - sum(v for d, v in c[2]) + sum(r.amount for r in c[3])
            ct["hidden"] += close >= c[1]
            ct["on_date_hidden"] += replay(c, ()) == 0
            assert all(brute(c, p) == 0 for p in plans)
            first = next(t for t, b, _ in path if b < c[1])
            eligible = [
                (i, min(first - 1, r.due), gap)
                for i, r in enumerate(c[3])
                if r.earliest < first and r.cap >= gap
            ]
            if not eligible:
                continue
            ct["eligible"] += 1
            largest = min(eligible, key=lambda p: (-c[3][p[0]].amount, p[0]))
            earliest = min(eligible, key=lambda p: (c[3][p[0]].due, p[0]))
            maxcap = min(eligible, key=lambda p: (-c[3][p[0]].cap, p[0]))
            # Use aggregate payer exposure at the worst cut for the local rule.
            t, b, groups = min(path, key=lambda x: x[1])

            def impact(a):
                return sum(
                    r.amount for r in c[3] if r.payer == a.payer and r.due < t <= r.late
                )

            local = min(
                eligible, key=lambda p: (-impact(c[3][p[0]]), -c[3][p[0]].amount, p[0])
            )
            if plans:
                ct["plans"] += 1
                if len(eligible) > 1:
                    ct["choice"] += 1
            for name, plan in [
                ("largest", largest),
                ("earliest", earliest),
                ("cap", maxcap),
                ("local", local),
            ]:
                verified = brute(c, plan) == 0
                ct[name] += verified
                assert verified == (plan in plans)
                if name == "local" and plans and not verified and len(examples) < 3:
                    examples.append(str((mode, c, plans, local, path)))
        full.update(ct)
        print(mode, dict(ct))
    print("pooled", dict(full))
    print(
        "milliseconds p50 p95",
        median(overall),
        sorted(overall)[int(0.95 * len(overall))],
    )
    print("one case", examples[0] if examples else "-")
    assert (
        (full["total"], full["plans"], full["largest"], full["local"])
        == (14000, 2251, 2057, 2102)
        if n == 2000 and seed == 943050
        else True
    )
    return full


if __name__ == "__main__":
    score()
