from trial import Invoice, solve, brute, possible
from random import Random
from collections import Counter


def generate(r, tiny=False, nin=None, npay=None, mode=None):
    n = nin or r.randint(1, 5 if tiny else 10)
    q = npay or r.randint(1, 3 if tiny else 6)
    end = 6 if tiny else 28
    unit = 1 if tiny else 100
    u = 5 if tiny else 100000
    same = mode == "cluster" or (mode is None and r.randrange(2))
    receipts = []
    for i in range(n):
        due = r.randint(1, end)
        late = r.randint(due, end)
        if mode == "late":
            late = end
        amt = r.randint(1, u) * unit
        cap = r.randint(0, amt // unit) * unit if mode != "full" else amt
        receipts.append(
            Invoice(
                r.randrange(max(n // 2, 1)) if same else i,
                amt,
                due,
                late,
                r.randint(1, due),
                cap,
            )
        )
    days = [r.randint(1, end) for i in range(q)]
    if mode == "same":
        days = [receipts[0].due] * q
    if mode == "early":
        days = [r.randint(1, end // 2) for _ in range(q)]
    if mode == "back":
        days = [r.randint(end // 2, end) for _ in range(q)]
    payments = [(d, unit * r.randint(1, u * max(1, n // q))) for d in days]
    floor = unit * r.randint(0, u)
    if tiny:
        cash = floor + r.randint(-2, sum(a for _, a in payments))
    else:
        cash = floor + r.randint(0, sum(a for _, a in payments) // unit) * unit
    return (
        cash,
        floor,
        payments,
        receipts,
        r.randint(0 if tiny else 1, min(3, len(set(a.payer for a in receipts)))),
    )


def all_locks(c):
    for i, r in enumerate(c[3]):
        for d in range(r.earliest, r.due + 1):
            for a in range(1, r.cap + 1):
                yield i, d, a


def exact(c):
    gap = brute(c)
    if gap == 0:
        return gap, []
    winners = []
    for p in all_locks(c):
        if brute(c, p) == 0:
            winners.append(p)
    if winners:
        minimum = min(w[2] for w in winners)
        winners = [p for p in winners if p[2] == minimum]
        winners = [
            max(x for x in winners if x[0] == i) for i in set(w[0] for w in winners)
        ]
    return gap, sorted(winners, key=lambda a: (-a[1], a[0]))


def check(n=5000):
    r = Random(421709)
    ct = Counter()
    for i in range(n):
        c = generate(r, True)
        gap, plans, path = solve(c)
        oracle = exact(c)
        assert (gap, plans) == oracle, (c, solve(c), oracle)
        ct["no_breach" if not gap else "feasible" if plans else "infeasible"] += 1
        ct["subsets"] += sum(1 for k in possible(c))
        ct["candidate_locks"] += sum(1 for k in all_locks(c)) if gap else 0
    print("oracle", n, ct, flush=True)


if __name__ == "__main__":
    check(10000)
