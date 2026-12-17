from trial import Invoice, solve, replay, possible, brute
import json
from pathlib import Path

fixture = json.loads(
    (Path(__file__).resolve().parents[2] / "contracts" / "examples.json").read_text()
)
row = fixture["cash_response"]["baseline"]["months"][1]
opening = fixture["cash_response"]["baseline"]["months"][0]["closing_cash_piastres"]
floor = fixture["cash_request"]["safety_floor_piastres"]


def example(k):
    return (
        opening,
        floor,
        [(15, row["payments_piastres"])],
        [
            Invoice(0, 7000000, 4, 20, 2, 5000000),
            Invoice(1, 5000000, 12, 24, 7, 5000000),
            Invoice(2, 6500000, 22, 27, 10, 5000000),
            Invoice(3, 6500000, 25, 25, 25, 0),
        ],
        k,
    )


c = example(1)
assert sum(r.amount for r in c[3]) == row["receipts_piastres"]
assert (
    opening + row["receipts_piastres"] - c[2][0][1]
    == row["closing_cash_piastres"]
    == 37000000
)
assert solve(c)[:2] == (3000000, [(2, 14, 3000000)])
assert brute(c, (0, 4, 3000000)) == 1000000
assert brute(c, (2, 14, 2999999)) == 1
assert brute(c, (2, 15, 3000000)) == 3000000
assert solve(example(2))[:2] == (8000000, [])
for k in range(3):
    print(k, solve(example(k)))
for p in (
    None,
    (0, 4, 3000000),
    (1, 12, 3000000),
    (2, 14, 3000000),
    (2, 14, 2999999),
    (2, 15, 3000000),
):
    print(p, [(late, replay(c, late, p)) for late in possible(c) if 3 not in late])
