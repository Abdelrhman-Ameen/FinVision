"""Reusable typed statements. The ledger, not the language model, owns the arithmetic."""

from dataclasses import replace
from decimal import Decimal, ROUND_CEILING
import json
import re

from .cash_plan import fmt
from .financial_program import InvalidProgram
from .ledger import Derived, LABELS, overlay
from .facts import canonical

# Alternatives are sets of required accounting roles, independent of products and sectors.
RECIPES = {
    "break_even": (("fixed", "contribution"), ("fixed", "price", "variable")),
    "net": (("income", "expense", "withdrawal"), ("income", "expense")),
}


def pending_role(project):
    """Accept a bare answer only when there is a single missing field."""
    active = project.active.keys()
    needed = [set(keys) - active for keys in RECIPES.get(project.pending_kind, ())]
    singletons = {next(iter(group)) for group in needed if len(group) == 1}
    return next(iter(singletons)) if len(singletons) == 1 and all(needed) else ""


def statement(kind, entries):
    recipe = next((keys for keys in RECIPES[kind] if set(keys) <= entries.keys()), None)
    if recipe is None:
        raise InvalidProgram("missing_roles")
    rows = [entries[key] for key in recipe]
    currencies = {r.currency for r in rows if r.currency}
    periods = {r.period for r in rows if r.period not in {"unknown", "one_time"}}
    if (
        len(currencies) > 1
        or len(periods) > 1
        or any(r.value < 0 or r.value >= Decimal("1e19") for r in rows)
    ):
        raise InvalidProgram("incompatible_inputs")
    v = {r.role: r.value for r in rows}
    if kind == "break_even":
        margin = v.get("contribution", v.get("price", 0) - v.get("variable", 0))
        if margin <= 0:
            raise InvalidProgram("nonpositive_contribution")
        result = (v["fixed"] / margin).to_integral_value(rounding=ROUND_CEILING)
        expression = f"ceil({fmt(v['fixed'])} ÷ {fmt(margin)})"
        unit = "units"
    else:
        result = v["income"] - v["expense"] - v.get("withdrawal", 0)
        expression = " − ".join(fmt(r.value) for r in rows)
        unit = next(iter(currencies), "")
    return dict(
        kind={"net": "surplus", "break_even": "break_even"}[kind],
        validation="validated",
        value=str(result),
        formula=expression,
        unit=unit,
        currency=next(iter(currencies), ""),
        inputs={r.role: str(r.value) for r in rows},
        spans={r.role: str(r.value) for r in rows},
        cadences={r.role: r.period for r in rows if r.period != "unknown"},
        dependencies=[r.key for r in rows],
        assumptions=[],
    )


def ledger_goal(question, plan, facts, ledger):
    from .business import answer, block
    from .chat_answers import calculated

    text = canonical(question)
    ar = bool(re.search("[ء-ي]", question))
    kinds = {g.kind for g in plan.goals}
    statement_only = bool(
        facts
        and not re.search(
            r"[?؟]|كام\b|كم\b|احسب|محتاج|عايز|هل\b|ينفع|ازاي|انهي|ليه|ممكن|what|how|calculate|should", text
        )
    )
    # Keep unrelated figures out of saved scalar roles. Complex requests go to the program compiler.
    scalar = all(f.role == "money" for f in facts)
    if not scalar or (not statement_only and not (kinds & {"break_even", "net", "calculate", "record"})):
        return None
    roles = [b.role for b in plan.bindings]
    if not set(roles) <= set(LABELS) | {"prior", "context", "quantity", "sold", "unknown"}:
        return None
    try:
        project, tentative, changes = overlay(ledger, question, plan, facts)
    except ValueError:
        if ledger.projects and (plan.mode == "correction" or plan.scope == "resume"):
            raise InvalidProgram("ambiguous_update")
        return None
    active = project.active
    if not active:
        return None
    used = {entry.span for entry in changes.values()}
    excluded = set()
    for fact in facts:
        if fact.span_id in used:
            continue
        if re.search(r"(?:مش|بدل|instead of|not)\s*$", fact.left):
            excluded.add(fact.span_id)
        elif (
            fact.role == "money"
            and not fact.currency
            and fact.value == int(fact.value)
            and re.match(r"[ء-يa-z]+", fact.right)
            and roles[list(facts).index(fact)] in {"sold", "quantity", "context"}
            and {"income", "expense"} <= changes.keys()
        ):
            excluded.add(fact.span_id)
        else:
            return None
    if not changes and facts:
        return None
    from .planner import BREAK_EVEN_REQUEST

    kind = "break_even" if "break_even" in kinds or BREAK_EVEN_REQUEST.search(text) else "net"
    if project.pending_kind and statement_only and changes:
        kind = project.pending_kind
        statement_only = False
    ready = any(set(keys) <= active.keys() for keys in RECIPES[kind])
    flow_request = "net" in kinds or (
        "calculate" in kinds
        and set(changes) <= {"income", "expense", "withdrawal"}
        and not project.pending_kind
        and not re.search(r"هامش|نسبه|margin|ratio|percent", text)
    )
    if (
        not statement_only
        and not ready
        and kind != "break_even"
        and (not flow_request or not active.keys() & {"expense", "income"})
    ):
        return None
    if (
        not statement_only
        and not changes
        and not re.search(r"تعادل|الحسبه|الصافي|break.even|calculate|balance|profit", text)
    ):
        return None
    if (statement_only and (kind == "break_even" or not ready)) or not ready:
        labels = "، ".join(
            f"{LABELS[e.role] if ar else e.role} {fmt(e.value)} {e.currency}" for e in changes.values()
        )
        prefix = (
            ("الأرقام اللي ذكرتها" if ar else "Your inputs")
            if not tentative
            else ("في الافتراض ده" if ar else "In this scenario")
        )
        ask = "تحب تحسب إيه بالأرقام دي؟" if ar else "Which result would you like to calculate?"
        if not ready and kind == "break_even":
            ask = (
                ("كام المصروف الثابت لنفس الفترة؟" if ar else "What are fixed costs for this period?")
                if "fixed" not in active
                else (
                    "كام مساهمة الوحدة بعد التكلفة المتغيرة، أو سعر بيعها وتكلفتها؟"
                    if ar
                    else "What is contribution per unit, or unit price and variable cost?"
                )
            )
        if not ready and kind == "net" and not statement_only:
            ask = (
                ("كام إجمالي الإيراد لنفس الفترة؟" if ar else "What was revenue for the same period?")
                if "income" not in active
                else ("كام إجمالي المصاريف لنفس الفترة؟" if ar else "What were expenses for the same period?")
            )
        project = replace(project, pending_kind=kind if not statement_only and not ready else "")
        result = answer([block(f"{prefix} {labels}.", "user_stated_fact")] if labels else [], ask)
        result["facts"] = [
            {"id": e.key, "role": e.role, "status": e.status, "span": e.span} for e in changes.values()
        ]
    else:
        calc = statement(kind, active)
        if not changes.keys() <= calc["inputs"].keys():
            return None
        calc["excluded"] = sorted(excluded)
        calc["fact_status"] = "hypothetical" if tentative else "derived"
        label = (
            ("حد التعادل بالوحدات" if ar else "Break-even units")
            if kind == "break_even"
            else ("المتبقي بعد المسحوبات" if ar else "Remaining after drawings")
            if "withdrawal" in active
            else ("الصافي حسب البنود المذكورة" if ar else "Net of supplied flows")
        )
        result = calculated(
            f"{label}  {calc['formula']} = {fmt(Decimal(calc['value']))} {calc['unit']}.", "", calc["kind"]
        )
        result["calculation"] = calc
        derived = Derived(
            f"d{ledger.version + 1}", calc["value"], tuple(calc["dependencies"]), json.dumps(calc)
        )
        project = replace(project, results=(*project.results[-7:], derived), pending_kind="")
    result["scenario_only"] = tentative
    return result, ledger if tentative else ledger.save(project)
