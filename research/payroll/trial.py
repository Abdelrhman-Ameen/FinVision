"""Exploratory decision audit. No external packages."""

from dataclasses import dataclass
from itertools import combinations
from collections import Counter


@dataclass(frozen=True)
class Invoice:
    """Integer piastres and calendar days within a single synthetic month."""

    payer: int
    amount: int
    due: int
    late: int
    earliest: int
    cap: int


def worst(case, lock=None):
    """Compute per-cut minima. The delayed groups can differ between cuts."""
    opening, floor, pays, ins, k = case
    # opening plus each pre-credit cut, including dates without any credit.
    path = []
    for t in sorted({1, *[t for t, v in pays]}):
        bal = opening - sum(v for d, v in pays if d <= t)
        loss = Counter()
        for j, row in enumerate(ins):
            x = lock[2] if lock and j == lock[0] else 0
            if x and lock[1] < t:
                bal += x
            if row.due < t:
                bal += row.amount - x
                if t <= row.late:
                    loss[row.payer] += row.amount - x
        drop = sorted(((-v, p) for p, v in loss.items() if v))[:k]
        path.append((t, bal + sum(m for m, _ in drop), tuple(p for m, p in drop)))
    return max(0, floor - min(b for d, b, g in path)), path


def solve(case):
    """Check the minimum amount and the last legal clearing day per invoice.

    Each fixed stress path gains either x or zero at a given cut. Thus any
    feasible lock must cover the largest gap G. Moving G by the first
    breach works wherever a larger permissible amount would work.
    """
    gap, path = worst(case)
    if not gap:
        return 0, [], path
    first = next(t for t, b, _ in path if b < case[1])
    plans = []
    for i, row in enumerate(case[3]):
        # latest day of the feasible prefix
        d = min(row.due, first - 1)
        if d >= row.earliest and gap <= row.cap and not worst(case, (i, d, gap))[0]:
            plans.append((i, d, gap))
    return gap, sorted(plans, key=lambda a: (-a[1], a[0])), path


def possible(case):
    groups = sorted({r.payer for r in case[3]})
    for n in range(min(case[-1], len(groups)) + 1):
        yield from combinations(groups, n)


def replay(case, late, lock=None):
    """Independent event replay for one fixed set of payers, with debits first."""
    opening, floor, pays, ins, k = case
    events = [(t, -a) for t, a in pays]
    for i, row in enumerate(ins):
        value = row.amount
        if lock and i == lock[0]:
            events.append((lock[1], lock[2]))
            value -= lock[2]
        events.append((row.late if row.payer in late else row.due, value))
    b = low = opening
    for day, money in sorted(events):
        b += money
        low = min(b, low)
    assert b == opening + sum(r.amount for r in ins) - sum(m for t, m in pays)
    return max(0, floor - low)


def brute(case, plan=None):
    return max(replay(case, g, plan) for g in possible(case))
