"""Read captured HTTP answers and summarize matched latency and reviewed outcomes."""

import argparse
from collections import Counter
import csv
import json
from pathlib import Path
from statistics import median, quantiles


ROOT = Path(__file__).resolve().parent
KINDS = ("calc", "clarify", "mixed", "research", "general")


def load_runs():
    runs = {}
    for path in sorted(ROOT.glob("*.jsonl")):
        answers = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]
        runs[path.stem] = {row["id"]: row for row in answers}
        if len(runs[path.stem]) != len(answers):
            raise ValueError(f"Duplicate case ID in {path.name}")
    return runs


def show_answers(runs, names, ids):
    all_ids = sorted(set().union(*(runs[name] for name in names)))
    for key in all_ids:
        if ids and key not in ids:
            continue
        sample = next(runs[name][key] for name in names if key in runs[name])
        print(f"\n{key} {sample['kind']} [{sample['expected']}] {sample['question']}")
        for name in names:
            if key not in runs[name]:
                continue
            row = runs[name][key]
            body = row["result"]
            blocks = " / ".join(block["text"] for block in body.get("blocks", []))
            sources = " | ".join(src["id"] for src in body.get("sources", []))
            print(f"  {name} {row['http']} {row['seconds']:6.2f}s {body.get('status', '')} {body.get('route', '')}")
            print(f"    {blocks} {body.get('limitations') or body.get('error') or ''}")
            if sources:
                print(f"    Sources: {sources}")


def speed(rows):
    times = [row["seconds"] for row in rows]
    if not times:
        return "—"
    if len(times) == 1:
        return f"{times[0]:.2f}/—"
    return f"{median(times):.2f}/{quantiles(times, n=10, method='inclusive')[-1]:.2f}"


def print_stats(runs):
    review_path = ROOT / "review.csv"
    grades = {}
    if review_path.exists():
        with review_path.open(encoding="utf-8", newline="") as file:
            grades = {row["id"]: row for row in csv.DictReader(file)}
    for name, rows in runs.items():
        values = list(rows.values())
        statuses = Counter(row["result"].get("status", str(row["http"])) for row in values)
        by_kind = Counter(row["kind"] for row in values if grades.get(row["id"], {}).get(name) == "1")
        passed = sum(by_kind.values())
        print(f"{name:24} {len(rows):2}  {speed(values):12}  {passed:2} {dict(by_kind)}  {dict(statuses)}")
    for mode in ("expanded_on", "expanded_off", "earlier_on", "earlier_off"):
        gemma, qwen = (f"{model}_{mode}" for model in ("gemma", "qwen"))
        if gemma not in runs or qwen not in runs:
            continue
        common = set(runs[gemma]) & set(runs[qwen])
        for kind in ("all",) + KINDS:
            matched = [key for key in sorted(common) if kind == "all" or runs[gemma][key]["kind"] == kind]
            passed_both = [key for key in matched if all(grades.get(key, {}).get(name) == "1" for name in (gemma, qwen))]
            for label, group in (("matched", matched), ("both passed", passed_both)):
                if group:
                    gemma_rows, qwen_rows = ([runs[name][key] for key in group] for name in (gemma, qwen))
                    difference = median(a["seconds"] - b["seconds"] for a, b in zip(gemma_rows, qwen_rows))
                    print(f"{mode:15} {kind:9} {label:11} {len(group):2} {speed(gemma_rows):12} {speed(qwen_rows):12} {difference:+.2f}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--answers", nargs="+")
    parser.add_argument("--ids", nargs="*")
    args = parser.parse_args()
    if args.answers:
        show_answers(load_runs(), args.answers, set(args.ids or []))
    else:
        print_stats(load_runs())
