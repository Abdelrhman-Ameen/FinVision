"""Closed SSA interpreter. Only normalized input references and earlier nodes are legal."""

from dataclasses import dataclass
from decimal import Decimal, localcontext
import re
from typing import Literal

from pydantic import Field

from .facts import canonical
from .financial_program import InvalidProgram, Program, Quantity
from .generation import GenerationProblem, remaining_calls
from .reasoning import Contract


class Step(Contract):
    op: Literal[
        "add",
        "sub",
        "mul",
        "div",
        "less",
        "plus",
        "needed",
        "months",
        "convert",
        "batches",
        "allocate",
        "reconcile",
        "annual_yield",
        "check_monthly",
        "prorate",
    ]
    left: str
    right: str


class Spec(Contract):
    steps: list[Step] = Field(min_length=1, max_length=32)


@dataclass(frozen=True)
class Node:
    amount: Quantity
    refs: frozenset
    currency: str = ""
    period: str = ""


UNITS = {
    "price": "price",
    "variable": "price",
    "contribution": "price",
    "payment": "price",
    "quantity": "count",
    "produced": "count",
    "sold": "count",
    "loss": "count",
    "yield": "count",
    "exchange": "fx",
    "rate": "ratio",
    "duration": "count",
}
EXCLUDED = {"context", "proposed", "prior"}


def require(condition, reason):
    if not condition:
        raise InvalidProgram(reason)


def source(fact, role):
    require(fact.role != "index", "period_index")
    unit = UNITS.get(role, "cash")
    require(role != "unknown" and fact.fact_status != "superseded", "ambiguous_role")
    require(fact.value.is_finite() and 0 <= fact.value < Decimal("1e19"), "bounds")
    require((fact.role == "ratio") == (unit == "ratio"), "rate_dimension")
    require(unit != "ratio" or fact.value <= 100, "rate")
    require((fact.role not in {"duration", "count", "measure"} or unit == "count"), "dimension")
    require(not (unit == "count" and (fact.currency or (fact.role != "measure" and fact.value % 1))), "count")
    require(fact.unit_basis != "reciprocal", "fraction")
    value = fact.value / 100 if unit == "ratio" else fact.value
    period = fact.period_type if fact.period_type in {"day", "week", "month", "year"} else ""
    return Node(Quantity(value, unit, fact.span_id), frozenset([fact.span_id]), fact.currency, period)


def rate_check(question, binding, left, op, roles, refs):
    from .relations import local_balance, local_operands

    text = canonical(question)
    require(binding.base and canonical(binding.base) in text, "rate_base")
    phrase = canonical(binding.base)
    require(bool(re.search("[a-zء-ي]", phrase)), "rate_base")
    require(op in {"mul", "plus", "less", "annual_yield"}, "rate_operator")
    # A rate scoped to a local balance cannot absorb unrelated postings.
    # Require evidence in the same clause for cross-account reductions.
    if local_balance(phrase):
        f = refs[binding.ref]
        local = {item.span_id for item in local_operands(text, f, refs.values())}
        if any(roles[r] in {"price", "income", "total"} for r in local):
            require(all(r in local or roles[r] == "exchange" for r in left.refs), "rate_scope")
            require(any(roles[r] in {"price", "income", "total"} for r in left.refs), "rate_scope")
            require(all(r in left.refs for r in local if roles[r] == "rate"), "rate_scope")
    # A percentage described as applying after a deduction cannot bind to a raw amount.
    net = re.search(r"بعد|صافي|\b(?:after|net)\b", phrase)
    if net:
        require(len(left.refs) > 1, "net_base")
    elif re.search(
        r"اجمالي|سعر البيع|قيمه البيع|المبيعات|الايراد|\b(?:gross|sales|revenue|selling price)\b", phrase
    ):
        basis = {roles[k] for k in left.refs}
        require(
            basis <= {"price", "income", "total", "quantity", "sold", "produced", "exchange"}
            and basis & {"price", "income", "total"},
            "gross_base",
        )
    if re.search("فوق|زياده|markup|increase", phrase):
        require(op == "plus", "rate_direction")
    if re.search("خصم|discount", phrase) and not re.search("بعد|after", phrase):
        require(op != "plus", "rate_direction")
    require(not any(roles[r] in EXCLUDED for r in left.refs), "excluded_base")


def execute(spec, question, facts, bindings, ar=True):
    refs = {f.span_id: f for f in facts}
    by_id = {b.ref: b for b in bindings}
    require(len(by_id) == len(bindings) and set(by_id) == set(refs), "coverage")
    roles = {k: b.role for k, b in by_id.items()}
    p = Program(facts)
    nodes = {}
    dispositions = {}
    for key, f in refs.items():
        role = roles[key]
        if role in EXCLUDED:
            require(role != "prior" or f.fact_status == "superseded", "unproven_exclusion")
            require(
                role != "context"
                or f.role in {"duration", "count", "index", "alias"}
                or re.search(
                    r"bank balance|cash on hand|رصيد|في الدرج|في البنك", f.left[-18:] + " " + f.right[:12]
                ),
                "unproven_exclusion",
            )
            require(
                role != "proposed" or re.search(r"هل|صح|is it|correct", canonical(question)),
                "unproven_exclusion",
            )
            dispositions[key] = role
            continue
        n = nodes[key] = source(f, role)
        p.inputs[key] = dict(
            span_id=key,
            literal=f.literal,
            unit=n.amount.unit,
            role=role,
            status=f.fact_status,
            value=str(n.amount.value),
            currency=f.currency,
            period=f.period_type,
        )
        dispositions[key] = "used"
    from .typed_graph import dimensions, reconcile

    ev, graph = dimensions(spec, facts, bindings)
    for key, row in p.inputs.items():
        row["dimension"] = graph[key].as_text()
    required = set(nodes)
    require(required, "no_operands")
    users = set()
    # Distinct prices may use the very same derived volume. Track the
    # producing subtree so equal values or just a shared rate do not suffice.
    shapes = {k: k for k in nodes}
    volume_rates = {k: {} for k in nodes}
    for i, step in enumerate(spec.steps, 1):
        op, x, y = step.op, step.left, step.right
        require(x in nodes and y in nodes and x != y, "forward_or_duplicate")
        users.update([x, y])
        left, right = nodes[x], nodes[y]
        a, b = left.amount, right.amount
        if op == "mul" and "fx" in {a.unit, b.unit}:
            op = "convert"
            if a.unit == "fx":
                left, right, a, b = right, left, b, a
        if op == "mul" and {a.unit, b.unit} == {"count", "price"}:
            bases = {
                refs[k].unit_basis
                for k in left.refs | right.refs
                if refs[k].unit_basis not in {"item", "total", "rate", "installments"}
            }
            require(len(bases) <= 1, "unit_basis")
        if op == "mul" and (a.unit == "ratio" or (a.unit == "count" and b.unit == "price")):
            left, right, a, b = right, left, b, a
        shared = left.refs & right.refs
        ref = f"t{i}"
        shapes[ref] = (op, shapes[a.ref], shapes[b.ref])
        volume_rates[ref] = {**volume_rates[a.ref], **volume_rates[b.ref]}
        if a.unit == "count" and b.unit == "ratio" and op in {"mul", "plus", "less"}:
            volume_rates[ref][b.ref] = shapes[ref]
        # A quantity can price several distinct inputs or allocate a total back to units.
        require(
            not shared
            or (
                op in {"div", "add", "sub"}
                and all(
                    roles[r] in {"quantity", "produced", "sold"}
                    or (
                        roles[r] == "rate"
                        and r in volume_rates[a.ref]
                        and volume_rates[a.ref][r] == volume_rates[b.ref].get(r)
                    )
                    for r in shared
                )
                and (op == "div" or a.unit == b.unit == "cash")
            )
            or (
                op == "sub"
                and any(roles[k] == "rate" for k in right.refs)
                and all(roles[r] in {"deposit", "total", "duration"} for r in shared)
            ),
            "double_count",
        )
        currency = left.currency or right.currency
        period = left.period or right.period
        require(
            op == "check_monthly" or not (left.period and right.period and left.period != right.period),
            "period",
        )
        require(
            op == "convert" or not (left.currency and right.currency and left.currency != right.currency),
            "currency",
        )
        require(
            not (
                op == "sub"
                and any(roles[k] == "income" for k in right.refs)
                and any(roles[k] in {"expense", "fixed"} for k in left.refs)
            ),
            "direction",
        )
        detail = {}
        if op in {"add", "sub"} and a.unit == b.unit == "price":
            bases = {
                refs[k].unit_basis
                for k in left.refs | right.refs
                if refs[k].unit_basis not in {"item", "total", "rate"}
            }
            require(len(bases) <= 1, "unit_basis")
        if b.unit == "ratio":
            require(b.ref in by_id, "rate_base")
            rate_check(question, by_id[b.ref], left, op, roles, refs)
            detail = {"base_ref": a.ref, "basis_text": by_id[b.ref].base}
        with localcontext() as ctx:
            ctx.prec = 38
            if op == "months":
                require(
                    a.unit == b.unit == "cash"
                    and not left.period
                    and right.period == "month"
                    and a.value >= 0
                    and b.value > 0,
                    "period",
                )
                amount = Quantity(a.value / b.value, "months", "")
                currency = period = ""
            elif op == "annual_yield":
                require(a.unit == "cash" and a.value >= 0 and b.unit == "ratio" and 0 <= b.value <= 1, "rate")
                amount = Quantity(a.value * b.value, "annual", "")
            elif op == "check_monthly":
                require(
                    a.unit == "annual"
                    and b.unit == "cash"
                    and right.period == "month"
                    and abs(a.value / 12 - b.value) < 1,
                    "period",
                )
                amount = Quantity(a.value, "annual", "")
            elif op == "prorate":
                require(a.unit == "annual" and b.unit == "count" and roles.get(b.ref) == "duration", "period")
                period = ""
                amount = Quantity(a.value * b.value / 12, "cash", "")
            elif op == "batches":
                require(
                    a.unit == b.unit == "count" and b.value > 0 and a.value % b.value == 0,
                    "inventory_balance",
                )
                amount = Quantity(a.value / b.value, "count", "")
            elif op == "allocate":
                require(
                    a.unit == "cash" and b.unit == "count" and roles.get(b.ref) == "duration" and b.value > 0,
                    "period",
                )
                amount = Quantity(a.value / b.value, "cash", "")
            elif op == "reconcile":
                require(a.unit == b.unit == "cash" and a.value == b.value, "duplicate_total")
                amount = Quantity(a.value, "cash", "")
            elif op in {"less", "plus"}:
                require(
                    b.unit == "ratio" and a.unit in {"cash", "price", "count"} and 0 <= b.value <= 1, "rate"
                )
                amount = Quantity(a.value * (1 + b.value if op == "plus" else 1 - b.value), a.unit, "")
            elif op == "convert":
                from .planner import named_currencies

                # A rate must quote the source currency, not merely connect two different amounts.
                require(b.ref in refs and roles[b.ref] == "exchange", "fx")
                quote = refs[b.ref]
                # An ISO prefix may be consumed by the amount scanner ("EUR 42 EGP").
                prefix = re.split(r"\d", quote.literal, 1)[0]
                anchor = re.split(r"[،,.؛;]", quote.left)[-1] + " " + prefix
                currencies = named_currencies(anchor)
                require(currencies == {left.currency}, "fx_basis")
                require(
                    a.unit in {"cash", "price"}
                    and b.unit == "fx"
                    and b.value > 0
                    and left.currency
                    and right.currency
                    and left.currency != right.currency,
                    "fx",
                )
                currency = right.currency
                amount = Quantity(a.value * b.value, a.unit, "")
            elif op == "needed":
                require(
                    a.unit == "cash" and b.unit == "price" and a.value >= 0 and b.value > 0, "contribution"
                )
                amount = Quantity(
                    (a.value / b.value).to_integral_value(rounding="ROUND_CEILING"), "count", ""
                )
            elif op == "mul" and a.unit == b.unit == "count":
                require(ev.rates.get(a.ref) == b.ref or ev.rates.get(b.ref) == a.ref, "unit_basis")
                amount = Quantity(a.value * b.value, "count", "")
            else:
                require("fx" not in {a.unit, b.unit} and a.unit != "ratio", "dimension")
                require(not (b.unit == "ratio" and op != "mul"), "rate_operator")
                amount = p.op(op, a, b)
                p.steps.pop()
        require(amount.value.is_finite() and abs(amount.value) <= Decimal("1e28"), "bounds")
        if amount.unit == "count" and b.unit == "ratio":
            physical = [refs[k] for k in left.refs if roles[k] != "rate"]
            require(
                physical
                and all(roles[f.span_id] in {"quantity", "produced", "sold", "yield"} for f in physical),
                "dimension",
            )
            require(not amount.value % 1 or all(f.role == "measure" for f in physical), "fractional_count")
        current = Quantity(amount.value, amount.unit, ref)
        nodes[ref] = Node(current, left.refs | right.refs, currency, period)
        p.steps.append(
            dict(
                id=ref,
                op=op,
                args=[a.ref, b.ref],
                value=str(current.value),
                unit=current.unit,
                dimension=graph[ref].as_text(),
                currency=currency,
                **detail,
            )
        )
    unused = required - nodes[ref].refs
    require(unused <= reconcile(ev, nodes[ref].refs), "unused_operand")
    for r in unused:
        dispositions[r] = "reconciled"
        users.add(r)
    require(set(nodes) - {ref} <= users, "unused_operand")
    p.currency = currency
    require(current.unit in {"cash", "price", "count", "months"}, "dimension")
    value = p.result("result", current)
    measures = {refs[k].unit_basis for k in nodes[ref].refs if refs[k].role == "measure"}
    suffix = {
        "months": "شهر" if ar else "months",
        "count": next(iter(measures)) if len(measures) == 1 else ("وحدة" if ar else "units"),
        "price": (currency + " / وحدة" if ar else currency + " / unit"),
    }.get(current.unit, currency)
    summary = (
        f"الناتج المشروط بالخطوات المعروضة {value} {suffix}."
        if ar
        else f"Result under the displayed calculation: {value} {suffix}."
    )
    note = (
        "راجع أساس كل نسبة والبنود في تفاصيل الحسبة قبل الاعتماد عليها."
        if ar
        else "Review the item assignments and rate bases in the calculation details."
    )
    report = p.report("program", summary, note)
    report["outputs"]["result"]["dimension"] = graph[ref].as_text()
    reconciled = [refs[k].literal for k, d in dispositions.items() if d == "reconciled"]
    if reconciled:
        report["assumption"] += (
            (
                " قيم اتراجعت مع الإجماليات من غير ما نضيفها مرتين: "
                if ar
                else " Reconciled against totals without double counting: "
            )
            + ", ".join(reconciled)
            + "."
        )
    return dict(
        report,
        coverage=dispositions,
        validation="conditional",
        identities=[dict(result=t, left=a, op=op, right=b) for t, a, op, b in ev.identities],
    )


async def compile_program(planner, question, facts, plan, ar, allocation=None):
    from .expressions import Formula, INSTRUCTIONS, tagged, validate
    import json

    require(remaining_calls() != 0, "budget")
    source_text = tagged(question, facts)
    from .thought import dimensional_pairs

    pairs = dimensional_pairs(facts, plan)
    instructions = INSTRUCTIONS
    if allocation:
        facts = allocation.operands
        source_text = json.dumps(
            dict(
                target="one equal installment of the unpaid balance",
                operands={**{k: v for k, v in allocation.roles.items() if v != "duration"}, "n": "duration"},
            )
        )
        instructions += "\nThe calendar has already selected and counted the remaining installments. Use that count unchanged. Exclude the already paid portion from the total. Return only the formula for one regular installment."
    # With equal numerical values the bare-number language is ambiguous.
    # Use normalized IDs directly rather than picking the first matching value.
    literals = [
        f.value / 100 if f.role == "ratio" else f.value for f in facts if f.role not in {"index", "alias"}
    ]
    symbolic = bool(allocation or len(set(literals)) != len(literals))
    from .relations import rate_groups

    groups = [] if allocation else rate_groups(question, facts, symbolic)
    scope_rule = (
        "\nFinish each local balance with its sequential adjustments before combining subtotals. "
        "Keep unrelated postings outside that balance. Never round money."
        if groups
        else ""
    )
    instructions += scope_rule
    text = (
        json.dumps(dict(request=source_text, local_balances=groups), ensure_ascii=False)
        if symbolic and groups
        else source_text
    )
    for attempt in range(2):
        try:
            if not symbolic and not attempt:
                from .thought import Steps, INSTRUCTIONS as POT, lower

                context = dict(request=question)
                if groups:
                    context["local_balances"] = groups
                if pairs:
                    amounts = {f.span_id: f.literal for f in facts}
                    context["unit_evidence"] = [
                        dict(input_count=amounts[q], cost_per_input_unit=amounts[p]) for p, q in pairs.items()
                    ]
                prompt = json.dumps(context, ensure_ascii=False) if groups or pairs else question
                raw = await planner.structured(POT + scope_rule, prompt, Steps.model_json_schema())
                formula = lower(Steps.model_validate_json(raw), facts, plan)
            else:
                schema = Formula.model_json_schema()
                schema["properties"]["expression"].pop("maxLength", None)
                raw = await planner.structured(instructions, text, schema)
                formula = Formula.model_validate_json(raw).expression
                if allocation:
                    formula = re.sub(r"\bn\b", allocation.denominator.span_id, formula)
            report = validate(formula, question, facts, plan, ar, allocation)
            report["proposal"] = "named_steps" if not symbolic and not attempt else "symbolic"
            return report
        except GenerationProblem as exc:
            if not attempt and exc.code == "incomplete_generation" and remaining_calls() != 0:
                # Retry truncated programs once using the compact reference language.
                text = source_text
                continue
            raise InvalidProgram("planner_unavailable") from exc
        except (ValueError, ArithmeticError) as exc:
            error = str(exc) if isinstance(exc, InvalidProgram) else "invalid_structure"
            # Only malformed code can be regenerated. Never repair an economic disagreement.
            if (
                attempt
                or remaining_calls() == 0
                or error
                not in {
                    "syntax",
                    "invalid_structure",
                    "unknown_reference",
                    "ungrounded_literal",
                    "bad_identifier",
                    "unknown_function",
                    "step_limit",
                    "forward_or_duplicate",
                }
            ):
                raise InvalidProgram(error) from exc
            text = json.dumps(
                dict(
                    source=source_text,
                    reason=error,
                    instruction="Use only the supplied IDs and approved arithmetic. No literals or assignments.",
                ),
                ensure_ascii=False,
            )
