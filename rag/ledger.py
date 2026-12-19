"""Bounded, immutable project memory. No generated prose, prompts or user identity."""

from dataclasses import dataclass, replace
from decimal import Decimal
import re

from .facts import Fact, canonical, hypothetical


@dataclass(frozen=True)
class Entry:
    key: str
    role: str
    value: Decimal
    currency: str
    period: str
    basis: str
    turn: int
    span: str
    status: str = "user_stated"

    def as_fact(self):
        return Fact(
            self.key,
            0,
            0,
            self.value,
            str(self.value),
            "money",
            "",
            self.basis,
            self.period,
            self.currency,
            self.status,
            "",
            "",
        )


@dataclass(frozen=True)
class Derived:
    key: str
    value: str
    dependencies: tuple[str, ...]
    receipt: str = ""


@dataclass(frozen=True)
class Project:
    name: str = ""
    entries: tuple[Entry, ...] = ()
    results: tuple[Derived, ...] = ()
    pending_kind: str = ""

    @property
    def active(self):
        return {entry.role: entry for entry in self.entries if entry.status != "superseded"}

    def revise(self, replacements):
        invalid = {e.key for e in self.entries if e.role in replacements}
        for result in self.results:
            if invalid.intersection(result.dependencies):
                invalid.add(result.key)
        previous = [
            replace(e, status="superseded")
            for e in self.entries
            if e.status == "superseded" or e.key in invalid
        ]
        live = [e for e in self.active.values() if e.key not in invalid]
        return replace(
            self,
            entries=tuple(previous[-16:] + live + list(replacements.values())),
            results=tuple(d for d in self.results if d.key not in invalid),
        )


def replacement_roles(project, facts):
    """A named replacement must also match the previous value in that slot."""
    resolved = {}
    for i, old in enumerate(facts):
        if i == 0 or old.fact_status != "superseded":
            continue
        new = facts[i - 1]
        matches = [
            role
            for role, r in project.active.items()
            if r.value == old.value and (not old.currency or r.currency == old.currency)
        ]
        anchored = [r for r in matches if re.search(ANCHORS[r], new.left)]
        if len(anchored) != 1 or new.role != "money" or old.role != "money":
            raise ValueError("prior_mismatch")
        resolved[new.span_id] = anchored[0]
        resolved[old.span_id] = "prior"
    return resolved


def tokens(text):
    pieces = re.findall(r"[a-z0-9]+|[ء-ي]+", canonical(text))
    return tuple(re.sub(r"^(?:[وبفل]?ال|لل)(?=.{3})", "", word) for word in pieces)


def declared_project(text):
    """Accept only a short, delimited, explicit ownership clause as a fallback."""
    match = re.match(
        r"^(?:انا |احنا )?(?:عندي|فاتح|عندنا|i (?:own|run)|we (?:own|run)) +([a-zء-ي ]{2,42})[،,.:]",
        canonical(text),
    )
    if not match:
        return ""
    phrase = match[1].strip()
    if len(phrase.split()) > 5 or re.search(
        r"مبيعات|ارباح|تكلف|ايراد|مصاريف|دخل|رصيد|جنيه|الف|مليون|profit|sales|expense|revenue", phrase
    ):
        return ""
    return phrase


def references(name, text):
    key = tokens(name)
    words = tokens(text)
    if not key:
        return False
    for start in range(len(words) - len(key) + 1):
        span = words[start : start + len(key)]
        if span == key or (
            span[1:] == key[1:] and len(key[0]) >= 3 and span[0][0] in "وبفل" and span[0][1:] == key[0]
        ):
            return True
    return False


@dataclass(frozen=True)
class Ledger:
    projects: tuple[Project, ...] = ()
    version: int = 0

    @property
    def current(self):
        return self.projects[-1] if self.projects else Project()

    def save(self, project):
        others = tuple(p for p in self.projects if tokens(p.name) != tokens(project.name))
        return Ledger((*others[-5:], project), self.version + 1)

    def mentioned(self, question):
        names = [p for p in self.projects if p.name and references(p.name, question)]
        if len(names) > 1:
            raise ValueError("project_conflict")
        return names[0] if names else None

    def select(self, question, plan):
        text = canonical(question)
        if known := self.mentioned(text):
            return known
        name = canonical(plan.project) if plan.project else declared_project(text)
        if plan.scope == "resume" and name and self.projects:
            raise ValueError("unknown_project")
        if plan.mode == "correction" or re.search(r"تصحيح|غلطت|بدل|correction|instead of", text):
            return self.current
        if (
            name
            and name != self.current.name
            and (
                not self.projects
                or plan.scope == "new"
                and re.search(r"عندي|فاتح|مشروع|نشاط|صاحبي|شرك|تاني|جديد|own|business|new|other", text)
            )
        ):
            return Project(name)
        return self.current


# Lexical corroboration of individual *roles*, never of a question or a business.
ANCHORS = {
    "fixed": r"ثابت|ايجار|عمالت|مصاريف.{0,14}شهري|fixed|rent|overhead|monthly costs?",
    "income": r"مبيعات|ايراد|دخل|بعت|بيع|حصلت|قبضت|sales|income|revenue|received|sold",
    "expense": r"تكلف|مصروف|مصاريف|دفعت|اشتريت|expenses?|costs?|paid|spent|bought",
    "price": r"سعر|بيع|بعت|باع|sell|selling|price|sold",
    "variable": r"تكلف|بيكلف|خامات|متغير|cost|variable",
    "contribution": r"مساهم|بتكسب|ربح الوحده|مكسب القطعه|contribution|per.unit profit",
    "withdrawal": r"مسحوب|سحب|احتياطي|ادخار|withdraw|drawing|reserve|set aside",
}
LABELS = {
    "fixed": "المصاريف الثابتة",
    "price": "سعر الوحدة",
    "variable": "تكلفة الوحدة",
    "contribution": "مساهمة الوحدة",
    "income": "الإيراد",
    "expense": "المصاريف",
    "withdrawal": "المسحوبات",
}


def corroborate(fact, role):
    context = fact.left[-40:]
    if re.search(ANCHORS["withdrawal"], context) or re.match(ANCHORS["withdrawal"], fact.right):
        return "withdrawal"
    # Prefer a specific unit contribution over a suggested selling price.
    if re.search(ANCHORS["contribution"], context):
        return "contribution"
    if role in ANCHORS and re.search(ANCHORS[role], context):
        return role
    hits = [r for r, pattern in ANCHORS.items() if re.search(pattern, context)]
    return hits[0] if len(hits) == 1 else ""


def overlay(ledger, question, plan, facts):
    from .accounting import pending_role

    project = ledger.select(question, plan)
    tentative = hypothetical(question) or plan.mode == "hypothetical"
    prior = project.active
    proposed = {}
    roles = {b.ref: b.role for b in plan.bindings}
    roles.update(replacement_roles(project, facts))
    bare = (
        pending_role(project) if len(facts) == 1 and not (facts[0].left or facts[0].right.strip(".،")) else ""
    )
    if bare:
        roles[facts[0].span_id] = bare
    for f in facts:
        if f.fact_status == "superseded":
            if not proposed or not any(prior.get(role) and prior[role].value == f.value for role in proposed):
                raise ValueError("prior_mismatch")
            continue
        if f.role != "money" or roles[f.span_id] not in ANCHORS:
            continue
        if re.search(r"(?:مش|بدل|instead of|not)\s*$", f.left):
            if not any(old.value == f.value for old in prior.values()):
                raise ValueError("prior_mismatch")
            continue
        role = bare or corroborate(f, roles[f.span_id])
        index = facts.index(f)
        if (
            not role
            and index
            and roles[f.span_id] == "expense"
            and roles[facts[index - 1].span_id] in {"quantity", "sold", "context"}
        ):
            role = "expense" if re.search(ANCHORS["expense"], facts[index - 1].left) else ""
        if not role:
            continue
        if role in proposed:
            raise ValueError("duplicate_role")
        old = prior.get(role)
        if (
            old
            and old.value != f.value
            and not tentative
            and plan.mode != "correction"
            and not re.search(r"تصحيح|غلطت|بدل|بقت|بقي|correct|changed|instead of", canonical(question))
        ):
            raise ValueError("ambiguous_update")
        if old and (
            (f.currency and old.currency and old.currency != f.currency)
            or (old.period != "unknown" and f.period_type not in ("unknown", old.period))
        ):
            raise ValueError("different_units")
        key = f"v{ledger.version + 1}_{f.span_id}"
        proposed[role] = Entry(
            key,
            role,
            f.value,
            f.currency or (old.currency if old else ""),
            old.period if old and f.period_type == "unknown" else f.period_type,
            f.unit_basis,
            ledger.version + 1,
            f.span_id,
            "hypothetical" if tentative else "user_stated",
        )
    return project.revise(proposed), tentative, proposed
