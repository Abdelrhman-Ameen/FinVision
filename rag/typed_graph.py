"""Dimensional pass for the bounded expression DAG. All unit IDs are turn-local."""

from dataclasses import dataclass
from .financial_program import InvalidProgram
from .relations import evidence, exchange_source


@dataclass(frozen=True)
class Dimension:
    numerator: str = ""
    denominator: str = ""

    def product(self, other):
        if not self.numerator:
            return other
        if not other.numerator:
            return self
        if self.denominator == other.numerator:
            return Dimension(self.numerator, other.denominator)
        if other.denominator == self.numerator:
            return Dimension(other.numerator, self.denominator)
        raise InvalidProgram("unit_basis")

    def as_text(self):
        return (self.numerator or "ratio") + ("/" + self.denominator if self.denominator else "")


def dimensions(spec, facts, bindings):
    """Infer unnamed price denominators from a unique linked quantity.

    Known source anchors win. Additive terms must agree. Neither currency
    conversion nor a production yield may be invented from the result.
    """
    ev = evidence(facts)
    units = dict(ev.units)
    roles = {b.ref: b.role for b in bindings}
    by_id = {f.span_id: f for f in facts}
    currency = {f.currency for f in facts if f.currency}
    fallback = next(iter(currency)) if len(currency) == 1 else "money"
    prices = {"price", "variable", "contribution", "payment"}
    for f in facts:
        k = f.span_id
        if roles[k] in {"quantity", "produced", "loss", "yield", "sold", "duration"}:
            units.setdefault(k, f.unit_basis if roles[k] == "duration" else "U" + str(len(units) + 1))
        if f.item_id.startswith("subset:"):
            units[k] = units[f.item_id.partition(":")[2]]
    link = {k: units[q] for k, q in ev.pairs.items() if q in units and roles[k] in prices}
    physical = {f.unit_basis: units[f.span_id] for f in facts if f.role == "measure" and f.span_id in units}
    for f in facts:
        if roles[f.span_id] in prices and f.unit_basis in physical:
            link[f.span_id] = physical[f.unit_basis]
    # A price expression can be a difference of quotes or a discounted quote.
    # Walk both sides so (p-c)*v and p*v-c*v get identical dimensions.
    terms = {k: {k} for k, v in roles.items() if v in prices}
    measures = {k: u for k, u in units.items() if roles[k] != "yield"}
    for i, s in enumerate(spec.steps, 1):
        ref = f"t{i}"
        a, b = s.left, s.right
        if s.op in {"add", "sub"} and a in terms and b in terms:
            terms[ref] = terms[a] | terms[b]
        if s.op in {"add", "sub"} and a in measures and b in measures:
            if measures[a] != measures[b]:
                raise InvalidProgram("unit_basis")
            measures[ref] = measures[a]
        for x, y in [(a, b), (b, a)]:
            if roles.get(y) in {"rate", "exchange"} and s.op in {"mul", "less", "plus", "convert"}:
                if x in terms:
                    terms[ref] = terms[x]
                if x in measures:
                    measures[ref] = measures[x]
            if s.op == "mul" and x in measures and y in ev.rates:
                measures[ref] = units[y]
            if s.op == "mul" and x in measures and y in terms:
                for k in terms[y]:
                    if link.setdefault(k, measures[x]) != measures[x]:
                        raise InvalidProgram("unit_basis")
    graph = {}
    for k, f in by_id.items():
        role = roles[k]
        cash = f.currency or fallback
        if role in {"context", "prior", "proposed"}:
            continue
        if role == "rate":
            d = Dimension()
        elif role == "exchange":
            d = Dimension(cash, exchange_source(f))
        elif role == "yield":
            if k not in ev.rates:
                raise InvalidProgram("unit_basis")
            d = Dimension(units[k], units[ev.rates[k]])
        elif k in units:
            d = Dimension(units[k])
        elif role in prices:
            d = Dimension(cash, link.get(k, "unit"))
        else:
            d = Dimension(cash)
        graph[k] = d
    for i, s in enumerate(spec.steps, 1):
        if s.left not in graph or s.right not in graph:
            raise InvalidProgram("forward_or_duplicate")
        a, b = graph[s.left], graph[s.right]
        if s.op in {"add", "sub", "reconcile"}:
            if a != b:
                raise InvalidProgram(
                    "currency"
                    if a.numerator in currency and b.numerator in currency and a.numerator != b.numerator
                    else "unit_basis"
                )
            d = a
        elif s.op in {"mul", "convert"}:
            if "exchange" in {roles.get(s.left), roles.get(s.right)}:
                src, quote = (b, a) if roles.get(s.left) == "exchange" else (a, b)
                if not quote.denominator or quote.denominator != src.numerator:
                    raise InvalidProgram("fx_basis")
            d = a.product(b)
        elif s.op == "div":
            if b.denominator:
                d = a.product(Dimension(b.denominator, b.numerator))
            else:
                d = Dimension(a.numerator, b.numerator)
        elif s.op == "needed":
            d = Dimension(b.denominator or "unit")
        elif s.op == "months":
            d = Dimension("month")
        elif s.op == "allocate":
            d = Dimension(a.numerator, b.numerator)
        else:
            d = a
        graph[f"t{i}"] = d
    return ev, graph


def reconcile(ev, used):
    """Close an equality in either direction, only when both other values are in scope."""
    covered = set(used)
    while True:
        prior = len(covered)
        for target, a, _, b in ev.identities:
            ids = {target, a, b}
            if target in covered or {a, b} <= covered:
                covered.update(ids)
        if len(covered) == prior:
            return covered - set(used)
