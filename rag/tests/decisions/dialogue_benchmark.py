"""Replay whole chat sessions and score predeclared checks against a local server."""

import argparse
import json
import re
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


def chat(base, payload):
    request = Request(
        base.rstrip("/") + "/api/chat",
        data=json.dumps(payload, ensure_ascii=False).encode(),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urlopen(request, timeout=100) as response:
            return response.status, json.load(response)
    except HTTPError as exc:
        return exc.code, json.load(exc)
    except (URLError, TimeoutError) as exc:
        return 0, {"error": str(exc)}


def check(case, status, response):
    content = "\n".join(block["text"] for block in response.get("blocks", []))
    sources = "\n".join(source["url"] for source in response.get("sources", []))
    checks = {"http": status == 200}
    if "route" in case:
        checks["route"] = response.get("route") == case["route"]
    if case.get("answer"):
        checks["has_answer"] = bool(content)
    if case.get("no_answer"):
        checks["no_answer"] = not content
    if case.get("no_web"):
        checks["no_web"] = not response.get("web_search")
    for key, against in (("text", content), ("source", sources)):
        if key in case:
            checks[key] = case[key].casefold() in against.casefold()
        if key + "_pattern" in case:
            checks[key + "_pattern"] = bool(re.search(case[key + "_pattern"], against, re.I))
    if "required_sources" in case:
        checks["required_sources"] = all(source in sources for source in case["required_sources"])
    if "exact_sources" in case:
        actual_sources = sources.splitlines()
        checks["exact_sources"] = len(actual_sources) == len(case["exact_sources"]) and all(
            any(expected in source for source in actual_sources) for expected in case["exact_sources"]
        )
    if "no_source" in case:
        checks["no_source"] = case["no_source"] not in sources
    return checks


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base")
    parser.add_argument("output", type=Path)
    parser.add_argument("--cases", type=Path, default=Path(__file__).with_name("dialogue_release.json"))
    args = parser.parse_args()
    cases = json.loads(args.cases.read_text(encoding="utf-8"))
    with args.output.open("w", encoding="utf-8") as log:
        for case in cases:
            previous, pending = [], ""
            for index, turn in enumerate(case["turns"], 1):
                payload = {"question": turn["q"], "previous_questions": previous}
                if pending:
                    payload["pending_clarification"] = pending
                started = time.monotonic()
                status, response = chat(args.base, payload)
                response.pop("feedback", None)  # Never persist a report or withdrawal capability.
                checks = check(turn, status, response)
                elapsed = round(time.monotonic() - started, 3)
                row = {"case": case["id"], "turn": index, "seconds": elapsed, "payload": payload,
                       "checks": checks, "response": response}
                log.write(json.dumps(row, ensure_ascii=False) + "\n")
                log.flush()
                print(f'{case["id"]}/{index} {elapsed:.1f}s: '
                      f'{", ".join(name for name, passed in checks.items() if not passed) or "pass"}', flush=True)
                if status == 200 and response.get("route") != "conversation":
                    context = response.get("context_update")
                    if context is None:
                        previous = [*previous, turn["q"]][-3:]
                    else:
                        previous = context["previous_questions"]
                        pending = context["pending_clarification"]


if __name__ == "__main__":
    main()
