"""Per-process controls for local inference, public facts and privacy-safe measurements."""

import asyncio
from collections import Counter, defaultdict, deque, OrderedDict
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from time import monotonic
import logging
import math

import httpx

from .web_search import PUBLIC_CONTEXT_TOPICS, WebSearchUnavailable, official_policy_decision, search_web
from .retrieval import HybridRetriever, active_index
from .passage_index import FILE


class PublicCache:
    """Only trusted code can construct keys. Never cache questions or private tool results."""

    def __init__(self, limit=128):
        self.data = OrderedDict()
        self.active = {}
        self.limit = limit
        self.failures = 0
        self.retry_after = 0
        self.slots = asyncio.Semaphore(4)

    async def get(self, key, fetch, ttl):
        now = monotonic()
        if key in self.data and self.data[key][0] > now:
            return self.data[key][1]
        if key in self.active:
            return await asyncio.shield(self.active[key])
        if now < self.retry_after or self.slots.locked() or len(self.active) >= 4:
            raise WebSearchUnavailable

        async def fill():
            try:
                async with self.slots:
                    value = await fetch()
                if value:
                    self.data[key] = (monotonic() + ttl, value)
                    self.data.move_to_end(key)
                    while len(self.data) > self.limit:
                        self.data.popitem(last=False)
                self.failures = 0
                return value
            except (WebSearchUnavailable, TimeoutError, httpx.HTTPError):
                self.failures += 1
                if self.failures >= 3:
                    self.retry_after = monotonic() + 30
                raise
            finally:
                self.active.pop(key, None)

        task = asyncio.create_task(fill())
        task.add_done_callback(lambda t: None if t.cancelled() else t.exception())
        self.active[key] = task
        return await asyncio.shield(task)

    async def close(self):
        tasks = list(self.active.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


async def policy_context(services):
    config = services.config
    if config.web_search == "off":
        return None
    topic = next(t for t in PUBLIC_CONTEXT_TOPICS if t.policy_release)
    try:
        rows = await search_web(
            services.web_client, config.web_search, topic.query, key=config.ollama_search_key
        )
    except WebSearchUnavailable:
        return None
    notice = official_policy_decision(topic.official_sources(rows), True)
    if not notice:
        return None
    text, row = notice
    return dict(
        text=text, url=row["source"], published=row.get("published"), title=row["title"], kind="official_data"
    )


def index_stamp(cache):
    folder = active_index(cache)
    passage = folder / FILE
    from .table_index import FILE as TABLE_FILE

    tables = folder / TABLE_FILE
    return (
        folder,
        passage.stat().st_mtime_ns if passage.exists() else None,
        tables.stat().st_mtime_ns if tables.exists() else None,
    )


async def refresh_index(application, cache, stats):
    before = application.state.index_stamp
    after = index_stamp(cache)
    if before == after:
        return False
    library = await asyncio.to_thread(HybridRetriever, cache)
    info = await asyncio.to_thread(stats, library.database)
    if after != index_stamp(cache):
        return False
    application.state.services = replace(application.state.services, library=library)
    application.state.corpus_stats = info
    application.state.index_stamp = after
    return True


async def watch_index(application, cache, stats):
    while True:
        await asyncio.sleep(30)
        try:
            await refresh_index(application, cache, stats)
        except Exception:
            logging.getLogger("uvicorn.error").warning(
                "FinChat index refresh failed. Previous generation retained."
            )


class Measurements:
    def __init__(self):
        self.times = defaultdict(lambda: deque(maxlen=1000))
        self.counts = Counter()
        self.reports = OrderedDict()
        self.versions = {
            p: sha256(Path(__file__).with_name(p).read_bytes()).hexdigest()[:16]
            for p in (
                "planner.py",
                "generation.py",
                "transactions.py",
                "workflow.py",
                "cash_plan.py",
                "evidence_guard.py",
                "web_search.py",
                "private_graph.py",
                "table_cells.py",
                "table_answers.py",
                "table_index.py",
            )
        }

    def timing(self, node, seconds):
        self.times[node].append(round(seconds * 1000, 2))

    def summary(self):
        return {
            "counts": dict(self.counts),
            "latency_ms": {
                name: {f"p{p}": sorted(values)[math.ceil(len(values) * p / 100) - 1] for p in (50, 95, 99)}
                for name, values in self.times.items()
                if values
            },
        }

    def record(self, key, route, status):
        self.counts[route + "." + status] += 1
        self.reports[key] = (route, None)
        while len(self.reports) > 1024:
            self.reports.popitem(last=False)

    def report(self, key, kind):
        if key not in self.reports or self.reports[key][1] is not None:
            return False
        route, _ = self.reports[key]
        self.reports[key] = (route, kind)
        self.counts["feedback." + route + "." + kind] += 1
        return True
