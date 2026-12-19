"""Score intended routes, exact calculator results, focus and external evidence independently."""
import argparse
from collections import Counter
import json
from pathlib import Path
from statistics import median

from decimal import Decimal, InvalidOperation

CALC = {"calculation", "calculation_and_retrieval", "cash_plan"}


def score(row):
    body = row["result"]
    route = body.get("route")
    blocks = body.get("blocks") or []
    sources = body.get("sources") or []
    # Old text-only runs cannot establish the semantics of a number or source.
    kind, expected = row["kind"], row["expected"]
    if row["http"] != 200:
        return "http_error"
    if kind == "clarify":
        ok = route in CALC | {"clarification"} and not blocks and bool(body.get("limitations"))
        return "pass" if ok else "miss"
    if kind in {"calc", "mixed"}:
        if route not in CALC or not blocks:
            return "miss"
        result = body.get("calculation") or {}
        if not result.get("inputs") or not result.get("formula") or not row.get("metric") or not row.get("unit"):
            return "unverified"
        try:
            exact = Decimal(str(result["value"])) == Decimal(str(expected).replace(",", ""))
        except (KeyError, InvalidOperation):
            return "wrong_calculation"
        if (not exact or result.get("kind") != row["metric"] or result.get("currency") != row["unit"]
                or body.get("status") != "answered"):
            return "wrong_calculation"
        if kind == "calc":
            return "pass"
    elif route in CALC:
        return "false_calculation"
    if not sources or not blocks:
        return "miss"
    if not row.get("evidence_ids"):
        return "unverified"
    refs = {s["number"]: s["id"] for s in sources}
    if any(refs.get(c) in row["evidence_ids"] for b in blocks for c in b["citations"]):
        return "reference_hit"
    return "miss"


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("results", nargs="+", type=Path)
    args = parser.parse_args()
    for file in args.results:
        rows = [json.loads(line) for line in file.read_text(encoding="utf-8").splitlines() if line]
        by_result = Counter(score(row) for row in rows)
        by_kind = {kind:Counter(score(row) for row in rows if row["kind"]==kind)
                   for kind in sorted({row["kind"] for row in rows})}
        print(file, len(rows), dict(by_result), "median", round(median(row["seconds"] for row in rows),2))
        print(by_kind)
        print("misses:", " ".join(row["id"]+":"+score(row) for row in rows if score(row)!="pass"))
