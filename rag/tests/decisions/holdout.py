"""Run external synthetic conversations or a local concurrency probe. No prompt logging."""

import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
import tempfile
from time import monotonic

from fastapi.testclient import TestClient

from rag.app import create_app
from rag.settings import Settings
from rag.tests.decisions.reliability import Loopback


def check(body, expected):
    if not expected or set(expected) - {
        "route",
        "status",
        "value",
        "scenario_only",
        "forbid_verified",
        "goals",
        "sources",
        "contains",
    }:
        raise ValueError("Missing or unknown expectation")
    ok = all(body.get(k) == expected[k] for k in ("route", "status") if k in expected)
    if "value" in expected:
        outputs = (body.get("analysis") or {}).get("outputs", {})
        actual = (body.get("calculation") or {}).get("value", outputs.get("result", {}).get("value"))
        ok &= (
            actual is None
            if expected["value"] is None
            else actual is not None and Decimal(str(actual)) == Decimal(str(expected["value"]))
        )
    if "scenario_only" in expected:
        ok &= bool(body.get("scenario_only")) == expected["scenario_only"]
    if expected.get("forbid_verified"):
        ok &= "verified_calculation" not in body.get("block_types", [])
    if "goals" in expected:
        ok &= [(g["kind"], g["status"]) for g in body.get("goals", [])] == [
            tuple(pair) for pair in expected["goals"]
        ]
    if "sources" in expected:
        ok &= len(body.get("sources", [])) >= expected["sources"]
    text = " ".join(b["text"] for b in body.get("blocks", []))
    return ok and all(t in text for t in expected.get("contains", []))


def run(client, turns):
    session = ""
    outputs = []
    for row in turns:
        then = monotonic()
        response = client.post("/api/chat", json=dict(session=session, question=row["question"]))
        body = response.json()
        session = body.get("context_update", {}).get("session", "")
        ok = response.status_code == 200 and session and check(body, row["expect"])
        outputs.append((response.status_code, bool(ok), round(monotonic() - then, 2)))
        if not session:
            break
    return outputs


def stress(client):
    def call(i):
        q = f"Revenue {1300 + i} EGP, expenses 200 EGP. How much net profit?"
        r = client.post("/api/chat", json=dict(question=q, session=""))
        if r.status_code == 429:
            assert int(r.headers["retry-after"]) > 0
            return None
        assert r.status_code == 200, r.status_code
        data = r.json()
        assert check(data, dict(value=1100 + i))
        return data["context_update"]["session"]

    with ThreadPoolExecutor(max_workers=8) as pool:
        tokens = list(filter(None, pool.map(call, range(8))))
    assert tokens and len(tokens) == len(set(tokens))
    print("Completed", len(tokens), "throttled", 8 - len(tokens))
    r = client.post("/api/chat", json={"question": "243 + 372", "session": ""})
    assert r.status_code == 200 and check(r.json(), dict(value=615))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--file", type=Path)
    parser.add_argument("--stress", action="store_true")
    args = parser.parse_args()
    if not (args.file or args.stress):
        parser.error("Provide --file or --stress")
    cfg = Settings.load()
    if cfg.provider != "ollama":
        parser.error("Local Ollama is required")
    cfg = replace(cfg, web_search="off", semantic_planner=True, planner_model=None)
    transport = Loopback(cfg.ollama_url, False)
    failures = 0
    with (
        tempfile.TemporaryDirectory() as td,
        TestClient(
            create_app(settings=cfg, transport=transport, feedback_dir=Path(td)), base_url="http://localhost"
        ) as client,
    ):
        if args.file:
            scenarios = json.loads(args.file.read_text(encoding="utf-8-sig"))
            if not isinstance(scenarios, list) or not scenarios:
                raise ValueError("Expected a nonempty array of synthetic conversations")
            for index, turns in enumerate(scenarios, 1):
                if not isinstance(turns, list) or not turns:
                    raise ValueError("Each case requires at least one turn")
                before = transport.calls
                report = run(client, turns)
                ok = len(report) == len(turns) and all(r[1] for r in report)
                failures += int(not ok)
                print(index, "PASS" if ok else "FAIL", report, transport.calls - before, flush=True)
        if args.stress:
            stress(client)
        print("model", cfg.model, "calls", transport.calls, "failed cases", failures)
    raise SystemExit(int(failures != 0))


if __name__ == "__main__":
    main()
