"""Read-only FinChat tools. The graph never receives the profile, question or provider clients."""

import asyncio
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
import re
from typing import Annotated, Literal, TypedDict

from langgraph.graph import StateGraph, START, END
from langgraph.runtime import Runtime
from langsmith import tracing_context
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool


Money = Annotated[int, Field(ge=0, le=100_000_000_000)]


class Strict(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")


class Month(Strict):
    month: str = Field(pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$")
    receipts_piastres: Money
    payments_piastres: Money
    eligible_payments_piastres: Money
    fx_exposed_payments_piastres: Money


class Scenario(Strict):
    start_month_index: int = Field(ge=1, le=12)
    collection_delay_months: int = Field(ge=0, le=3)
    eligible_payment_delta_bps: int = Field(ge=-10000, le=10000)
    fx_payment_shock_bps: int = Field(ge=-10000, le=10000)


class CashRequest(Strict):
    currency: Literal["EGP"]
    opening_cash_piastres: int = Field(ge=-100_000_000_000, le=100_000_000_000)
    safety_floor_piastres: Money
    months: list[Month] = Field(min_length=1, max_length=12)
    scenario: Scenario


def validate_schedule(request):
    previous = None
    for row in request.months:
        year, month = map(int, row.month.split("-"))
        index = year * 12 + month
        if (
            previous is not None and index != previous + 1
        ) or row.eligible_payments_piastres + row.fx_exposed_payments_piastres > row.payments_piastres:
            raise ValueError("Invalid schedule")
        previous = index
    if request.scenario.start_month_index > len(request.months):
        raise ValueError("Invalid scenario start")


def verify_path(request, path, stress):
    """Independently reconcile the host's result. Never invent a monthly plan from annual figures."""
    validate_schedule(request)
    source = request.months
    scenario = request.scenario
    receipts = [0] * len(source)
    closing = request.opening_cash_piastres
    breach = None
    gap = deferred = 0
    if len(path["months"]) != len(source):
        raise ValueError("Schedule size changed")

    def delta(amount, rate):
        return int((Decimal(amount) * rate / 10000).quantize(Decimal(1), rounding=ROUND_HALF_UP))

    for i, (row, result) in enumerate(zip(source, path["months"], strict=True)):
        apply = stress and i + 1 >= scenario.start_month_index
        landing = i + (scenario.collection_delay_months if apply else 0)
        if landing < len(source):
            receipts[landing] += row.receipts_piastres
        else:
            deferred += row.receipts_piastres
        payments = row.payments_piastres
        if apply:
            payments += delta(row.eligible_payments_piastres, scenario.eligible_payment_delta_bps)
            payments += delta(row.fx_exposed_payments_piastres, scenario.fx_payment_shock_bps)
        closing += receipts[i] - payments
        if closing < request.safety_floor_piastres:
            breach = breach or row.month
            gap = max(gap, request.safety_floor_piastres - closing)
        expected = dict(
            month=row.month,
            receipts_piastres=receipts[i],
            payments_piastres=payments,
            closing_cash_piastres=closing,
        )
        if result != expected or any(type(result[k]) is not type(v) for k, v in expected.items()):
            raise ValueError("Unreconciled monthly result")
    totals = dict(
        first_breach_month=breach,
        peak_shortfall_piastres=gap,
        ending_cash_piastres=closing,
        deferred_receipts_piastres=deferred,
    )
    if any(type(path[k]) is not type(v) or path[k] != v for k, v in totals.items()):
        raise ValueError("Unreconciled totals")
    return totals


@dataclass(frozen=True)
class Capabilities:
    read: object
    official: object
    analyze: object = None
    method: object = None


class State(TypedDict, total=False):
    finance: dict
    policy: dict
    method: dict
    cash: dict
    answer: dict


async def read_company(_, runtime: Runtime[Capabilities]):
    return {"finance": await run_in_threadpool(runtime.context.read)}


async def read_method(_, runtime: Runtime[Capabilities]):
    # The lookup receives a fixed public category, never arbitrary uploaded content.
    read = runtime.context.method
    return {"method": read() if read else {}}


async def read_policy(_, runtime: Runtime[Capabilities]):
    # This capability takes no arguments. Never project private text into a search query.
    if runtime.context.official is None:
        return {"policy": {}}
    try:
        async with asyncio.timeout(7):
            return {"policy": await runtime.context.official() or {}}
    except (TimeoutError, ValueError, ConnectionError):
        return {"policy": {}}


async def read_cash(_, runtime: Runtime[Capabilities]):
    if runtime.context.analyze is None:
        return {"cash": {}}
    try:
        return {"cash": await run_in_threadpool(runtime.context.analyze)}
    except (TimeoutError, ValueError, KeyError, TypeError, ArithmeticError, ConnectionError):
        return {"cash": {"unavailable": True}}


def fuse(state: State):
    data = state["finance"]
    if state["method"]:
        data["method"] = state["method"]
    if state["policy"]:
        data["official"] = state["policy"]
    if state["cash"]:
        data["cash_analysis"] = state["cash"]
    return {"answer": data}


def compile_graph():
    graph = StateGraph(State, context_schema=Capabilities)
    for node in (read_company, read_policy, read_cash, read_method):
        graph.add_node(node)
        graph.add_edge(START, node.__name__)
    graph.add_node(fuse)
    graph.add_edge(["read_company", "read_policy", "read_cash", "read_method"], "fuse")
    graph.add_edge("fuse", END)
    return graph.compile(name="PrivateFinChat")


PRIVATE_GRAPH = compile_graph()


def facts(selection):
    from .company_context import lookup_company, company_context

    q = selection["question"]
    result = lookup_company(**selection)
    formulas = [
        (
            r"current ratio|نسب[ةه] التداول",
            "current_ratio",
            "current_assets",
            "short_term_liabilities",
            "ratio",
        ),
        (
            r"working capital|ر[اأ]س المال العامل",
            "working_capital",
            "current_assets",
            "short_term_liabilities",
            "difference",
        ),
        (r"net profit margin|هامش صافي الربح", "net_margin", "net_profit", "sales", "percent"),
    ]
    requested = [item for item in formulas if re.search(item[0], q, re.I)]
    if not requested:
        return result
    base = {k: v for k, v in selection.items() if k != "question"}
    result.update(calculations=[], missing=[])
    seen = {r["field"] for r in result["items"]}
    for _, kind, left, right, op in requested:
        try:
            rows = company_context(**base, fields=[left, right])["items"]
        except ValueError:
            result["missing"].append(kind)
            continue
        a, b = [Decimal(r["amount"]) for r in rows]
        if op != "difference" and b <= 0:
            result["missing"].append(kind)
            continue
        for row in rows:
            if row["field"] not in seen:
                result["items"].append(row)
                seen.add(row["field"])
        value = a - b if op == "difference" else a / b * (100 if op == "percent" else 1)
        unit = {"difference": selection["currency"], "percent": "%", "ratio": "x"}[op]
        result["calculations"].append(
            dict(
                kind=kind,
                value=format(value, ".4f"),
                unit=unit,
                fields=[left, right],
                formula=left
                + (" - " if op == "difference" else " / ")
                + right
                + (" × 100" if op == "percent" else ""),
            )
        )
    if result["items"]:
        result["status"] = "found"
    return result


def preflight(selection, request):
    """Reject a conflicting scope before scheduling any optional source or host call."""
    from .company_context import _period, company_context

    keys = {k: selection[k] for k in ("profile", "period_end", "currency")}
    keys["basis"] = selection.get("basis", "actual")
    row = _period(**keys)
    if request is None:
        return
    validate_schedule(request)
    end = date.fromisoformat(keys["period_end"])
    first = end + timedelta(days=1)
    if (
        first.day != 1
        or first.isoformat()[:7] != request.months[0].month
        or request.currency != keys["currency"]
    ):
        raise ValueError("Schedule must begin immediately after the selected period in the same currency")
    if "cash_balance" in row["amounts"]:
        balance = company_context(**keys, fields=["cash_balance"])["items"][0]["amount"]
        if Decimal(balance) * 100 != request.opening_cash_piastres:
            raise ValueError("Opening cash does not reconcile with the reviewed closing cash")


TIMING = re.compile(r"عجز|ت[اأ]خر|ت[اأ]خير|delay|shortfall|cash gap", re.I)


def method_reader(question, library, schedule):
    """Select reviewed methods by tool purpose. No embedding, search, model or private text in the reader."""
    if library is None:
        return None
    if schedule or TIMING.search(question):
        key = "retail-dated-cash-flow"
    elif re.search(r"working capital|ر[اأ]س المال العامل", question, re.I):
        key = "retail-working-capital"
    else:
        return None
    arabic = bool(re.search("[ء-ي]", question))

    def read():
        from .chat_answers import citation

        row = library.by_id.get(key)
        if (
            not row
            or row.get("origin") != "curated"
            or row.get("kind") != "practice"
            or "GLOBAL" not in row.get("regions", [])
        ):
            return {}
        lines = row["text"].split("\n")
        text = row["finding_ar"] if arabic else lines[-2] if len(lines) >= 2 else ""
        return {"text": text, "source": citation(1, row)} if text else {}

    return read


async def private_turn(selection, *, policy=None, cash_request=None, cash_engine=None, library=None):
    def analyze():
        if cash_engine is None:
            return {"unavailable": True}
        validate_schedule(cash_request)
        result = cash_engine(cash_request.model_dump())
        if result["mode"] != "live" or result["currency"] != "EGP":
            raise ValueError("Live EGP output required")
        return {
            key: verify_path(cash_request, result[key], key == "scenario") for key in ("baseline", "scenario")
        }

    await run_in_threadpool(preflight, selection, cash_request)
    reader = method_reader(selection["question"], library, cash_request is not None)
    capabilities = Capabilities(lambda: facts(selection), policy, analyze if cash_request else None, reader)
    with tracing_context(enabled=False, parent=False):
        async with asyncio.timeout(18):
            state = await PRIVATE_GRAPH.ainvoke({}, context=capabilities, config={"callbacks": []})
    answer = state["answer"]
    q = selection["question"]
    if TIMING.search(q) and not cash_request:
        answer["needs_schedule"] = True
    if policy and not answer.get("official"):
        answer["policy_unavailable"] = True
    return answer
