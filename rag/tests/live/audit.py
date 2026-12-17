"""Audit both live runs. Check annual observations against the local WDI table."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
import sqlite3
from urllib.parse import urlparse

HERE = Path(__file__).parent
WDI = {
    51: ("FP.CPI.TOTL.ZG", ["EGY"], [2024]), 52: ("FP.CPI.TOTL.ZG", ["EGY"], [2019, 2022]),
    53: ("NY.GDP.MKTP.KD.ZG", ["MAR"], [2022]), 54: ("PA.NUS.FCRF", ["EGY"], [2021]),
    55: ("FP.CPI.TOTL.ZG", ["EGY", "TUN"], [2020]), 56: ("FR.INR.LEND", ["EGY"], [2018]),
    57: ("FP.CPI.TOTL.ZG", ["IND"], [2023]), 58: ("NY.GDP.MKTP.KD.ZG", ["JOR"], [2018, 2022]),
    59: ("PA.NUS.FCRF", ["KEN"], [2020]), 60: ("FP.CPI.TOTL.ZG", ["MAR", "TUN"], [2022, 2023]),
    85: ("FP.CPI.TOTL.ZG", ["EGY"], [2021]), 86: ("FP.CPI.TOTL.ZG", ["TUN"], [2022]),
    87: ("FP.CPI.TOTL.ZG", ["MAR"], [2023]),
}

def verify_wdi(case, db):
    indicator, countries, years = WDI[case["id"]]
    expected = {}
    for country in countries:
        for year in years:
            row = db.execute("SELECT value FROM observations WHERE indicator=? AND country=? AND year=?",
                             (indicator, country, year)).fetchone()
            if row and row[0] is not None:
                expected[f"wdi-{indicator.lower()}-{country.lower()}-{year}"] = format(row[0], ".8g")
    result = case["result"]
    sources = {s["id"]: s for s in result.get("sources", [])}
    if not expected or sources.keys() != expected.keys():
        return False
    for key, value in expected.items():
        source = sources[key]
        blocks = [b["text"] for b in result["blocks"] if source["number"] in b["citations"]]
        if not any(re.search(r"(?<![\d.])" + re.escape(value) + r"(?!\d)", b) for b in blocks):
            return False
    return True

def audit(case, db):
    r = case["result"]
    flags = []
    if case["http"] != 200:
        return ["http"]
    arabic = bool(re.search("[ء-ي]", case["question"]))
    limit = r.get("limitations", "")
    if arabic and re.search("[a-zA-Z]", limit) and not re.search("[ء-ي]", limit):
        flags.append("english_limit_ar")
    if not arabic and re.search("[ء-ي]", limit) and not re.search("[A-Za-z]", limit):
        flags.append("arabic_limit_en")
    sources = {s["number"]: s for s in r["sources"]}
    for b in r["blocks"]:
        if r["route"] != "conversation" and (not b["citations"] or any(
            n not in sources or urlparse(sources[n]["url"]).scheme != "https" for n in b["citations"]
        )):
            flags.append("citation_link")
        if r["route"] != "book_lookup":
            aw, ew = len(re.findall("[ء-ي]+", b["text"])), len(re.findall("[a-zA-Z]+", b["text"]))
            if (arabic and ew and not aw) or (not arabic and aw > ew):
                flags.append("block_language")
        for marker in re.findall(r"[\[(]([1-9](?:\s*[,،]\s*[1-9])*)[\])]", b["text"]):
            if not set(map(int, re.findall(r"\d", marker))) <= set(b["citations"]):
                flags.append("inline_mismatch")
    if case["id"] in WDI and not verify_wdi(case, db):
        flags.append("wdi")
    return sorted(set(flags))

def load(path):
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    assert [r["id"] for r in rows] == list(range(1, 101))
    assert len({r["question"] for r in rows}) == 100
    return rows

def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("directory", type=Path)
    cli.add_argument("database", type=Path)
    args = cli.parse_args()
    first = load(args.directory/"baseline.jsonl")
    last = load(args.directory/"verified.jsonl")
    criteria = (HERE/"criteria.txt").read_text(encoding="utf-8-sig").splitlines()
    assert len(criteria) == 100
    with sqlite3.connect(args.database.resolve().as_uri()+"?mode=ro", uri=True) as db:
        audit_rows = []
        for before, after, expectation in zip(first, last, criteria, strict=True):
            assert before["question"] == after["question"] and before["previous_questions"] == after["previous_questions"]
            audit_rows.append(dict(id=after["id"], expectation=expectation, before=audit(before, db), after=audit(after, db)))
    (args.directory/"checks.json").write_text(json.dumps(audit_rows, ensure_ascii=False, indent=2), encoding="utf8")
    for key in ["before", "after"]:
        print(key, Counter(flag for row in audit_rows for flag in row[key]))
    for run in [first,last]:
        print("HTTP", Counter(r["http"] for r in run), "status", Counter(r["result"].get("status") for r in run))

if __name__ == "__main__":
    main()
