import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
from time import perf_counter
from urllib.request import Request, urlopen
from urllib.error import HTTPError

def run(row, port):
    key, kind, expected, prompt = row.split("|", 3)
    q, *history = prompt.split(" || ")
    request = Request(f"http://127.0.0.1:{port}/api/chat", data=json.dumps({"question":q,"previous_questions":history}).encode(),
                      headers={"Content-Type":"application/json"})
    start = perf_counter()
    try:
        with urlopen(request, timeout=145) as response:
            status, data = response.status, json.load(response)
    except HTTPError as exc:
        status, data = exc.code, json.load(exc)
    except OSError as exc:
        status, data = 0, {"error":str(exc)}
    data.pop("feedback", None)  # Never persist a report or withdrawal capability.
    return dict(id=key, kind=kind, expected=expected, question=q, previous_questions=history,
                http=status, seconds=round(perf_counter()-start,3), result=data)

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    parser.add_argument("--port", type=int, default=8011)
    parser.add_argument("--cases", type=Path, default=Path(__file__).with_name("holdout.txt"))
    parser.add_argument("--workers", type=int, default=1)
    args = parser.parse_args()
    rows = [r for r in args.cases.read_text(encoding="utf-8-sig").splitlines() if r]
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8", buffering=1) as out, ThreadPoolExecutor(args.workers) as pool:
        for row in pool.map(lambda row: run(row,args.port), rows):
            out.write(json.dumps(row, ensure_ascii=False)+"\n")
            print(row["id"],row["http"],row["result"].get("route"),row["seconds"],flush=True)
