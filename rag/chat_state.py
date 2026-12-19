"""Data shared by FinChat nodes. Live services never enter the graph state."""

from dataclasses import dataclass
from datetime import date
from operator import add
from typing import Annotated, TypedDict

import httpx

from .generation import Draft, Gemini, Ollama
from .indicators import IndicatorMatch
from .planner import Plan, ResearchQuery
from .retrieval import HybridRetriever
from .settings import Settings
from .turn_context import ResolvedTurn
from .web_search import PublicContext
from .reasoning import IntentPlan
from .ledger import Ledger
from .facts import Fact


@dataclass(frozen=True)
class Services:
    config: Settings
    library: HybridRetriever
    planner: Ollama | Gemini
    generator: Ollama | Gemini
    web_client: httpx.AsyncClient
    metrics: object | None = None


class TurnInput(TypedDict):
    ledger: Ledger
    raw_question: str
    market: str
    history: list[str]
    pending: str


class TurnOutput(TypedDict, total=False):
    updated: Ledger
    turn: ResolvedTurn
    answer: dict
    error: str


@dataclass(frozen=True)
class Candidate:
    draft: Draft
    records: list[dict]
    route: str
    related: list[dict] | None = None


@dataclass(frozen=True)
class Search:
    query: str
    question: str
    history: list[str]
    mode: str
    missing_fact: bool


class ObservationTask(TypedDict):
    index: int
    question: str
    country: str


class ChatState(TurnInput, TurnOutput, total=False):
    goal: IntentPlan | None
    facts: tuple[Fact, ...]
    table_request: bool
    arabic: bool
    previous: list[str]
    calculation_history: list[str]
    query: str
    country: str
    cutoff: date | None
    metric: IndicatorMatch | None
    observations_found: Annotated[list[tuple[int, IndicatorMatch | None]], add]
    public_context: PublicContext | None

    calculation: tuple[str, str] | None
    calculation_operation: str
    receipt: dict
    unified_research: ResearchQuery | None
    facet: str
    plan: Plan | None
    evidence_request: str
    wants_public_research: str
    practical_request: str
    isolated_topic: str
    factual_request: str
    pilot: str

    research: ResearchQuery | None
    lookup: bool
    evidence_query: str
    retrieved: list[dict]
    draft: Draft
    generation_error: str
    candidate: Candidate

    search: Search
    local_answer: dict
    web_records: list[dict]
    web_draft: Draft
    alternate: str
    original_records: list[dict]
    retried: bool
