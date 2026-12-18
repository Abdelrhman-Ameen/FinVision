"""Short-lived, process-local, immutable conversation snapshots for the localhost UI."""

from collections import OrderedDict
from dataclasses import dataclass
from decimal import Decimal
import json
import re
import secrets
from time import monotonic

from .cash_plan import fmt, normalize
from .food_decisions import ORDER_AR, ORDER_EN, SETUP_AR, SETUP_EN
from .planner import collect_amounts, currency_name


@dataclass(frozen=True)
class OpeningExpense:
    capital: Decimal
    cost: Decimal
    currency: str
    role: str

    def calculation(self):
        return {
            "kind": "opening_balance",
            "currency": self.currency,
            "value": str(self.capital - self.cost),
            "formula": f"capital - {self.role}",
            "inputs": {"capital": str(self.capital), self.role: str(self.cost)},
        }

    def recall(self, question):
        text = normalize(question).strip()
        tokens = set(re.findall(r"\w+", text.casefold()))
        if not tokens.intersection(
            {
                "دفعت",
                "صرفت",
                "فضل",
                "فاضل",
                "باقي",
                "الباقي",
                "المتبقي",
                "الرصيد",
                "اتصرف",
                "spend",
                "pay",
                "balance",
                "left",
                "remaining",
            }
        ):
            return None
        if tokens - set(
            (
                "طب طيب و انا ايه وايه دلوقتي كام كان اللي هو من لي معايا عايز اعرف "
                "دفعت صرفت فضل فاضل باقي الباقي المتبقي الرصيد ليه علي في الفلوس اتصرف "
                "how much did i spend pay have what is my balance left remaining and now"
            ).split()
        ):
            return None
        ar = bool(re.search(r"[ء-ي]", text))
        role = (
            ("تكاليف التشغيل أو أول طلبية قبل التحصيل" if ar else "operations or initial supplies before receipts")
            if self.role == "inventory"
            else ("المكان والتجهيزات" if ar else "premises and equipment")
        )
        unit = currency_name(self.currency, ar)
        equation = f"{fmt(self.capital)} − {fmt(self.cost)} = {fmt(self.capital - self.cost)} {unit}"
        return (
            f"التكلفة اللي ذكرتها لـ{role} هي {fmt(self.cost)} {unit}. المتبقي من رأس المال {equation}."
            if ar
            else f"Your stated cost for {role} was {fmt(self.cost)} {unit}. Remaining capital is {equation}."
        )


@dataclass(frozen=True)
class Snapshot:
    history: tuple[str, ...] = ()
    pending: str = ""
    expense: OpeningExpense | None = None
    receipt: str = ""

    def verified_result(self, question):
        if not self.receipt or not re.fullmatch(
            r"(?:what was the last result|show (?:the |my )?last calculation|repeat the calculation|"
            r"اخر (?:حساب|حسبه|نتيجه)(?: كانت? كام)?|وريني اخر حسبه|كرر الحسبه)[؟?.! ]*",
            normalize(question).strip(),
            re.I,
        ):
            return None
        from .chat_answers import calculated

        calc = json.loads(self.receipt)
        ar = bool(re.search(r"[ء-ي]", question))
        unit = calc.get("unit") or calc.get("currency", "")
        label = "آخر نتيجة مؤكدة" if ar else "Last verified result"
        answer = calculated(f"{label} ({calc['kind']}) {calc['value']} {unit}.", "", "recall")
        answer["calculation"] = calc
        return answer

    def advance(self, question, answer):
        ctx = answer["context_update"]
        expense = None
        if answer.get("operation") == "opening_balance" and self.history:
            role = {ORDER_AR: "inventory", ORDER_EN: "inventory", SETUP_AR: "setup", SETUP_EN: "setup"}.get(
                self.pending
            )
            amounts, costs = collect_amounts(self.history[-1], []), collect_amounts(question, [])
            if role and len(amounts) == len(costs) == 1:
                capital, cost = amounts[0][1], costs[0][1]
                expense = OpeningExpense(capital.value, cost.value, capital.currency, role)
                answer["calculation"] = expense.calculation()
        # History is untrusted conversation context. Only Python receipts become facts.
        calc = answer.get("calculation", {})
        receipt = ""
        if (
            answer.get("route") in {"calculation", "calculation_and_retrieval"}
            and calc.get("formula")
            and calc.get("inputs")
            and Decimal(calc["value"]).is_finite()
        ):
            receipt = json.dumps(calc, ensure_ascii=False)
        return Snapshot(tuple(ctx["previous_questions"]), ctx["pending_clarification"], expense, receipt)


class Sessions:
    def __init__(self, limit=512, ttl=1800):
        self.entries = OrderedDict()
        self.limit, self.ttl = limit, ttl

    def put(self, snapshot):
        token = secrets.token_urlsafe(32)
        self.entries[token] = (monotonic() + self.ttl, snapshot)
        while len(self.entries) > self.limit:
            self.entries.popitem(last=False)
        return token

    def get(self, token):
        now = monotonic()
        while self.entries and next(iter(self.entries.values()))[0] <= now:
            self.entries.popitem(last=False)
        return self.entries.get(token, (None, None))[1]
