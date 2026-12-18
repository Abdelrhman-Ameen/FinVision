"""Compose API answers without calling a model or performing retrieval."""

import re
from urllib.parse import urlsplit

from .chat_state import Candidate, ChatState
from .generation import AnswerBlock, Draft


def citation(number: int, record: dict) -> dict:
    parsed = urlsplit(record["source"])
    if parsed.scheme != "https" or not parsed.hostname:
        raise ValueError("Non-HTTPS evidence reference")
    excerpt = record["text"]
    if record["origin"] == "curated":
        excerpt = "\n\n".join((record["finding_ar"], record["limit_ar"]))
    return {
        "number": number,
        "id": record["id"],
        "title": record["title"],
        "url": record["source"],
        "origin": record["origin"],
        **({"authority": record["authority"]} if record.get("authority") else {}),
        **({"indicator": record["indicator"]} if "indicator" in record else {}),
        "kind": record["kind"],
        "published": record.get("published"),
        "locator": record["locator"],
        "scope": record.get("scope") or ", ".join(record.get("countries", [])),
        "excerpt": excerpt[: 1900 if record.get("parent_id") else 900],
        **{
            key: record[key]
            for key in ("parent_id", "child_ids", "parent_start", "passage_offset", "cell")
            if key in record
        },
        "authors": record.get("authors", []),
        "publisher": record.get("publisher"),
        "license": record.get("license"),
        "rights_holder": record.get("rights_holder"),
        "modifications": record.get("modifications"),
    }


def reply(draft: Draft, records: list[dict], route: str, related: list[dict] | None = None) -> dict:
    used = sorted({number for block in draft.blocks for number in block.citations})
    return {
        **draft.model_dump(),
        "route": route,
        "sources": [citation(number, records[number - 1]) for number in used],
        "references": [citation(index, item) for index, item in enumerate(related or [], 1)],
    }


def calculated(text, followup, operation):
    return {
        "status": ("partial" if text else "insufficient") if followup else "answered",
        "route": "calculation",
        "operation": operation,
        "blocks": [{"text": text, "citations": []}] if text else [],
        "limitations": followup,
        "sources": [],
        "references": [],
    }


def insufficient(message: str) -> Draft:
    return Draft(status="insufficient", blocks=[], limitations=message)


def sourced_books(question: str, records: list[dict]) -> Draft:
    arabic = re.search(r"[\u0621-\u064A]", question)
    message = (
        "افتح المصدر عشان تقرأ الصفحة اللي جت في البحث وتكمل باقي الكتاب."
        if arabic
        else "Open a source to read the matched page and continue in the full book."
    )
    blocks = [
        AnswerBlock(
            text=" · ".join(
                part
                for part in (
                    book["title"],
                    book.get("publisher"),
                    str(book.get("published") or "")[:4],
                )
                if part
            ),
            citations=[number],
        )
        for number, book in enumerate(records[:4], 1)
    ]
    return Draft(status="answered", blocks=blocks, limitations=message)


def observation_answer(records: list[dict], limitations: list[str], arabic: bool) -> Draft:
    default = (
        "دي قراءات سنوية تاريخية. للمقارنة برقم شهري راجع تعريف المؤشر والفترة."
        if arabic
        else "These are historical annual observations."
    )
    return Draft(
        status="partial" if limitations else "answered",
        blocks=[
            AnswerBlock(text=record["text"], citations=[index]) for index, record in enumerate(records, 1)
        ],
        limitations=(" ".join(limitations) or default)[:500],
    )


def candidate(draft, records, route, related=None):
    return {"candidate": Candidate(draft, records, route, related)}


def complete_answer(state: ChatState, draft, records, route, related=None):
    facet = state["facet"]
    calculation = state["calculation"]
    calculation_operation = state["calculation_operation"]
    pilot = state["pilot"]
    arabic = state["arabic"]
    practical_request = state["practical_request"]
    answer = reply(draft, records, route, related)
    if facet != "general":
        answer["facet"] = facet
    if calculation:
        arithmetic = calculated(*calculation, calculation_operation)
        answer["blocks"] = arithmetic["blocks"] + answer["blocks"]
        answer["route"] = "calculation_and_retrieval"
        answer["operation"] = arithmetic["operation"]
        if state.get("receipt"):
            answer["calculation"] = state["receipt"]
        answer["limitations"] = " ".join(filter(None, (arithmetic["limitations"], answer["limitations"])))
        if draft.status == "insufficient" or arithmetic["status"] != "answered":
            answer["status"] = "partial" if answer["blocks"] else "insufficient"
    if pilot:
        heading = "تجربة مقترحة" if arabic else "Proposed test"
        answer["blocks"].append({"text": f"{heading}. {pilot}", "citations": []})
        if draft.status == "insufficient":
            answer["status"] = "partial"
    elif practical_request and answer["blocks"]:
        answer["status"] = "partial"
    return answer
