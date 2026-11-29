"""Score intended routes, exact calculator results, focus and external evidence independently."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
from statistics import median

DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩٫٬","0123456789.,")
NUMBER = r"(?<![\d.,])-?\d[\d,]*(?:\.\d+)?(?!\d|\.\d)"
CALC = {"calculation", "calculation_and_retrieval", "cash_plan"}


def score(row):
    body = row["result"]
    route = body.get("route")
    blocks = body.get("blocks") or []
    sources = body.get("sources") or []
    plain = blocks[0]["text"].translate(DIGITS) if blocks else ""
    head = re.split(r"(?:الحسبة\s*(?:هي|:)|(?:The )?[Cc]alculation(?: is|:))",plain,maxsplit=1)[0]
    values = [part.replace(",","") for part in re.findall(NUMBER,head)]
    kind, expected = row["kind"], row["expected"]
    ok = False
    correct_math = expected.replace(",","") in values
    if row["http"] != 200:
        return "http_error"
    if kind == "calc":
        ok = route in CALC and correct_math
    elif kind == "mixed":
        ok = route == "calculation_and_retrieval" and correct_math and bool(sources)
    elif kind == "clarify":
        ok = route == "calculation" and not blocks and bool(body.get("limitations"))
    elif kind == "research":
        ok = body.get("facet") == expected and route not in CALC and bool(sources)
    else:
        ok = route not in CALC and not body.get("facet") and bool(sources)
    if ok:
        return "pass"
    if route in CALC and kind in {"research","general"}:
        return "false_calculation"
    if route in CALC and kind in {"calc","mixed"} and blocks and not correct_math:
        return "wrong_calculation"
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
