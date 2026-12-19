"""Run the scenario set against a live loopback server and save full responses as JSONL."""
import argparse
import json
from pathlib import Path
from time import perf_counter
from urllib.error import HTTPError
from urllib.request import Request, urlopen

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--port", type=int, default=8011)
    parser.add_argument("--ids", type=int, nargs="+")
    args = parser.parse_args()
    url = f"http://127.0.0.1:{args.port}/api/chat"
    index = 0
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8", buffering=1) as log:
        for line in Path(__file__).with_name("scenarios.txt").read_text(encoding="utf-8-sig").splitlines():
            if line.startswith("# "):
                group = line[2:]
                continue
            if not line.strip():
                continue
            index += 1
            if args.ids and index not in args.ids:
                continue
            question, *history = line.split(" || ")
            payload = {"question": question, "previous_questions": history}
            req = Request(url, data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"})
            start = perf_counter()
            try:
                with urlopen(req, timeout=240) as resp:
                    code, result = resp.status, json.load(resp)
            except HTTPError as exc:
                code, result = exc.code, json.load(exc)
            except OSError as exc:
                code, result = None, {"error": str(exc)}
            result.pop("feedback", None)  # Never persist a report or withdrawal capability.
            entry = dict(id=index, group=group, **payload, http=code, seconds=round(perf_counter()-start, 2), result=result)
            print(json.dumps(entry, ensure_ascii=False), file=log)
            print(index, code, result.get("route"), entry["seconds"], flush=True)

if __name__ == "__main__":
    main()
