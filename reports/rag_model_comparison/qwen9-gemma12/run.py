import argparse
import asyncio
import json
from pathlib import Path
import sys
import time

import httpx

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parents[2]))

from cases import CALCULATIONS, FACTS
from rag.generation import GenerationProblem, Ollama, OLLAMA_CONTEXT
from rag.web_search import web_subject

MODELS = {
    "qwen": ("qwen3.5:9b", "http://127.0.0.1:11440", "http://127.0.0.1:8012"),
    "gemma": ("gemma4:12b-it-q4_K_M", "http://127.0.0.1:11439", "http://127.0.0.1:8013"),
}


async def local_evidence(generator):
    for case, turns, records in FACTS:
        previous = []
        for turn, (raw, expected) in enumerate(turns, 1):
            question = web_subject(raw, []) or raw
            started = time.perf_counter()
            try:
                draft = await generator.respond(question, previous, records, context={"evidence_mode": "look_up"})
                response = draft.model_dump()
                for block in response["blocks"]:
                    block["urls"] = [records[citation - 1]["source"] for citation in block["citations"]]
            except (GenerationProblem, httpx.HTTPError) as exc:
                response = {"error": getattr(exc, "code", type(exc).__name__)}
            yield {"case": case, "turn": turn, "question": raw, "expected": expected,
                   "seconds": round(time.perf_counter() - started, 3), "response": response}
            previous.append(question)


async def full_pipeline(client, app):
    sessions = [(case, turns) for case, turns, _ in FACTS] + CALCULATIONS
    for case, turns in sessions:
        previous, pending = [], ""
        for turn, (question, expected) in enumerate(turns, 1):
            payload = {"question": question, "previous_questions": previous, "pending_clarification": pending,
                       "country": "EGY"}
            started = time.perf_counter()
            events = []
            status, response = 0, {}
            try:
                async with client.stream("POST", f"{app}/api/chat", json=payload,
                                         headers={"Accept": "application/x-ndjson"}, timeout=60) as stream:
                    if stream.status_code != 200:
                        await stream.aread()
                        status, response = stream.status_code, stream.json()
                    else:
                        async for line in stream.aiter_lines():
                            event = json.loads(line)
                            if event.get("type") == "result":
                                status, response = event["http_status"], event["data"]
                            else:
                                events.append({**event, "second": round(time.perf_counter() - started, 3)})
            except (httpx.HTTPError, ValueError) as exc:
                response = {"error": type(exc).__name__}
            yield {"case": case, "turn": turn, "question": question, "expected": expected,
                   "seconds": round(time.perf_counter() - started, 3), "http_status": status, "events": events,
                   "payload": payload, "response": response}
            update = response.get("context_update", {})
            previous = update.get("previous_questions", [*previous, question][-3:])
            pending = update.get("pending_clarification", "")


async def run(label, phase, wait_ready):
    model, engine, app = MODELS[label]
    async with httpx.AsyncClient(trust_env=False, timeout=60) as client:
        started = time.monotonic()
        while True:
            app_status = (await client.get(f"{app}/api/status")).json()
            if app_status.get("ready") or time.monotonic() - started >= wait_ready:
                break
            await asyncio.sleep(5)
        if not app_status.get("ready") or app_status["model"] != model or app_status["web_search_provider"] != "exa":
            raise RuntimeError(f"Unexpected app status {app_status}")
        model_tag = next(item for item in (await client.get(f"{engine}/api/tags")).json()["models"]
                         if item["name"] == model)
        started = time.perf_counter()
        warm = await client.post(f"{engine}/api/chat", json={
            "model": model, "messages": [{"role": "user", "content": "رد بكلمة واحدة وهي جاهز."}],
            "stream": False, "think": False, "keep_alive": "20m",
            "options": {"num_ctx": OLLAMA_CONTEXT, "num_predict": 32, "temperature": 0},
        }, timeout=180)
        warm.raise_for_status()
        resident = (await client.get(f"{engine}/api/ps")).json()["models"]
        loaded = next(item for item in resident if item["name"] == model)
        meta = {"model": model, "digest": model_tag["digest"], "details": model_tag["details"],
                "ollama": (await client.get(f"{engine}/api/version")).json()["version"],
                "app": app_status, "context": OLLAMA_CONTEXT,
                "index": Path(".local/rag-expanded/public-index").read_text().strip(),
                "warmup_seconds": round(time.perf_counter() - started, 3),
                "allocated_vram_mib": round(loaded["size_vram"] / 2**20)}
        (ROOT / f"{label}-meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
        try:
            for name, runner in (("fixed", local_evidence(Ollama(engine, model, client))),
                                 ("live", full_pipeline(client, app))):
                if phase in {"both", name}:
                    with (ROOT / f"{label}-{name}.jsonl").open("w", encoding="utf-8") as log:
                        async for row in runner:
                            log.write(json.dumps(row, ensure_ascii=False) + "\n")
                            log.flush()
                            resp = row["response"]
                            print(label, name, row["case"], row["turn"], row["seconds"],
                                  resp.get("status"), resp.get("web_search", {}).get("status", ""), flush=True)
        finally:
            released = await client.post(f"{engine}/api/generate",
                                         json={"model": model, "keep_alive": 0, "stream": False}, timeout=30)
            released.raise_for_status()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("model", choices=MODELS)
    parser.add_argument("--phase", choices=("both", "fixed", "live"), default="both")
    parser.add_argument("--wait-ready", type=int, default=0)
    args = parser.parse_args()
    asyncio.run(run(args.model, args.phase, args.wait_ready))
