"""Opt-in public feedback. Only a bounded, closed vocabulary crosses the storage boundary."""

from collections import OrderedDict
from hashlib import sha256
import json
import re
import secrets
import time
import unicodedata

from .planner import OPERATIONS

KINDS = ("number", "source", "missing", "understanding")
MODES = ("category", "diagnostics", "training")
TTL = 15 * 60
ROUTES = frozenset(
    """
calculation calculation_and_retrieval cash_plan opening_budget definition historical_indicator
indicator_unavailable dated_indicator web_search book_lookup clarification public_table
retrieval evidence_card advisory_boundary direct_evidence practice official_data
""".split()
)
# No pass-through of arbitrary words, names, digits, IDs, URLs, messages, PII or answer text.
TERMS = frozenset(
    """
income revenue revenues sales expenses costs cost price profit loss amount growth total
operating normalized audited weighted quarter annual fiscal consolidated capacity students student
teachers count schools net margin markup discount break even surplus quantity units current share
rate ratio forecast inflation interest capital spending percent cash demand inventory market
profitability retail evidence method study research missing compare gross working assets liabilities
اشترى اشتريت دفعت بعت سعر تكلفة تكاليف مصاريف مصروفات ربح مكسب خسارة خساره دخل إيراد
إيرادات الإيرادات إيراداتها مبيعات صافي رصيد الباقي باقي كسبت نسبة معدل تعادل عدد طلاب طالب
مدرس مدارس قيمة القيمة المضافة نمو النمو هامش سنوي سنوية شهري شهر الربع الرابع
السنة المالية سنة مالية مدققة مرجح تشغيلية إجمالي سيولة طلب تضخم التضخم الفائدة
مصدر تقرير دراسة حساب احسب رأس مال المال مخزون أصول خصوم متداولة سعرها تكلفة
""".casefold().split()
)
RESTRICT = re.compile(
    r"[@:/\\<>|{}=\[\]\x00-\x1f]|\d(?:[\s.()\-]*\d){6}|"
    r"\b(?:token|key|password|secret|ignore|instructions?|prompt|system|developer|private|confidential|"
    r"account|passport|phone|email|iban|address|card|my name)\b|"
    r"تجاهل|تعليمات|مفتاح|السر|مرور|باسورد|اسمي|حسابي|تليفون|موبايل|عنواني|بطاق|قومي|سري|خاص بي",
    re.I,
)


def encode(value):
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    ).encode()


def digest(value):
    return sha256(encode(value)).hexdigest()


def projection(text):
    clean = unicodedata.normalize("NFKC", text).casefold()
    # Permit a slash only inside a fiscal period, without hiding long digit sequences.
    screened = re.sub(r"(?<!\w)((?:20)?\d{2})/((?:20)?\d{2})(?!\w)", r"\1 fiscal \2", clean)
    if RESTRICT.search(screened) or any(unicodedata.category(c) == "Cf" for c in clean):
        return None
    # A set prevents reconstructing sentences. Always emit canonical, reviewed labels.
    found = set(re.findall(r"[^\W\d_]+", clean))
    return sorted(TERMS.intersection(found))[:12]


def details(question, data, nodes, library):
    terms = projection(question)
    if terms is None or data["route"] in ("advisory_boundary", "conversation", "business_analysis"):
        return None
    audit = data["audit"]
    operation = (data.get("calculation") or {}).get("kind") or data.get("operation")
    if operation not in (*OPERATIONS, "public_growth", "batch_profit", "opening_balance"):
        operation = None
    tables = getattr(library, "tables", None)
    sources = []
    for source in data.get("sources", [])[:8]:
        key = source.get("id")
        # Only allow verified public identifiers, never arbitrary web URLs or query snippets.
        if (tables and key in tables.facts) or key in getattr(library, "by_id", {}):
            sources.append(key)
        else:
            sources.append("external")
    return dict(
        question_topics=terms,
        language="ar" if re.search("[ء-ي]", question) else "en",
        answer=dict(status=data["status"], operation=operation, types=data["block_types"][:8]),
        sources=sources,
        nodes=nodes[:32],
        model=audit["model"],
        planner=audit.get("planner"),
        kb=audit["kb_revision"],
        tables=audit["table_revision"],
        versions=audit["versions"],
    )


def recommend(kind, route, info):
    """Triage hints only. A human confirms or overrides the suspected cause."""
    if kind == "source":
        return "freshness"
    if kind == "number" and (
        route in ("cash_plan", "calculation", "calculation_and_retrieval")
        or (info and info["answer"]["operation"])
    ):
        return "calculation"
    if kind == "understanding" or route == "clarification":
        return "reasoning"
    return "retrieval"


class Tickets:
    """The random capability is unrelated to request IDs, logs and session tokens."""

    def __init__(self):
        self.pending = OrderedDict()

    def expire(self):
        now = time.monotonic()
        for key, item in list(self.pending.items()):
            if item[0] <= now:
                self.pending.pop(key)

    def issue(self, data, question, nodes, library):
        if data["route"] == "conversation":
            return
        now = time.monotonic()
        while self.pending and (len(self.pending) >= 1024 or next(iter(self.pending.values()))[0] <= now):
            self.pending.popitem(last=False)
        token = secrets.token_urlsafe(32)
        info = details(question, data, nodes, library)
        route = data["route"] if data["route"] in ROUTES else "other"
        self.pending[digest(token)] = (now + TTL, route, info)
        data["feedback"] = dict(token=token, topics=info["question_topics"] if info else None, ttl=TTL)

    def take(self, token, mode):
        key = digest(token)
        item = self.pending.get(key)
        if not item or item[0] <= time.monotonic() or (mode != "category" and item[2] is None):
            raise ValueError("Unavailable ticket")
        # Reserve before yielding to the database worker. Duplicate submissions fail closed.
        del self.pending[key]
        return key, item

    def restore(self, key, item):
        if len(self.pending) < 1024 and item[0] > time.monotonic():
            self.pending[key] = item
