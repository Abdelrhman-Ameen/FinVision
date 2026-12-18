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
from .planner import (
    BREAK_EVEN_REQUEST,
    Amount,
    Plan,
    break_even_roles,
    collect_amounts,
    currency_name,
    execute,
)
from .chat_answers import calculated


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

    def followup(self, question):
        """A reference to a previous payment can never supply new income."""
        text = normalize(question).casefold()
        simple = self.recall(question)
        if simple:
            answer = calculated(simple, "", "opening_balance")
            answer["calculation"] = self.calculation()
            return answer
        if not re.search(
            r"كانت? (?:تكلفه|بتاع|لايه)|اللي (?:قلت|دفع|صرف)|راس المال|المتبقي|عجز|what was|remaining capital|shortfall",
            text,
        ):
            return None
        ar = bool(re.search(r"[ء-ي]", text))
        values = [a for _, a in collect_amounts(question, [])]
        cited = bool(re.search(r"كانت? (?:تكلفه|بتاع|لايه)|اللي (?:قلت|دفع|صرف)|what was", text))
        if not cited and not re.search(r"راس المال|remaining capital", text):
            return None

        def clarify():
            answer = calculated(
                "",
                "حدد المبلغ المدفوع والتكلفة الجديدة بنفس العملة."
                if ar
                else "Confirm the previous payment and new cost in the same currency.",
                "opening_balance",
            )
            answer["route"] = "clarification"
            return answer

        if any(
            a.percent or a.cadence or a.time_unit or a.value < 0 or a.currency not in ("", self.currency)
            for a in values
        ):
            return clarify()
        if cited and values:
            if values[0].value != self.cost:
                return clarify()
            values.pop(0)
        if not values and not cited:
            return None
        if len(values) > 1 or (
            values
            and not re.search(r"هتكلف|هكلف|هدفع|هاصرف|طلب(?:يه|ة)|costs?|pay|spend", values[0].context, re.I)
        ):
            return clarify()
        msg = self.recall("فاضل كام" if ar else "what is my balance")
        calc = self.calculation()
        if values:
            if self.role == "inventory" and not re.search(r"اضافي|تاني|additional|another", text):
                return clarify()
            extra = values[0].value
            balance = self.capital - self.cost
            net = balance - extra
            unit = currency_name(self.currency, ar)
            label = ("العجز" if ar else "shortfall") if net < 0 else ("المتبقي" if ar else "remaining")
            equation = f"{fmt(balance)} − {fmt(extra)} = {fmt(net)} {unit}"
            msg += (
                f" لو دفعت التكلفة الجديدة، {equation}. {label} {fmt(abs(net))} {unit}."
                if ar
                else f" After the proposed payment, {equation}. The {label} is {fmt(abs(net))} {unit}."
            )
            calc["inputs"]["proposed_cost"] = str(extra)
            calc.update(
                kind="projected_balance", value=str(net), formula=calc["formula"] + " - proposed_cost"
            )
        answer = calculated(msg, "", calc["kind"])
        answer["calculation"] = calc
        return answer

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
            (
                "تكاليف التشغيل أو أول طلبية قبل التحصيل"
                if ar
                else "operations or initial supplies before receipts"
            )
            if self.role == "inventory"
            else ("المكان والتجهيزات" if ar else "premises and equipment")
        )
        unit = currency_name(self.currency, ar)
        equation = f"{fmt(self.capital)} − {fmt(self.cost)} = {fmt(self.capital - self.cost)} {unit}"
        return (
            f"المبلغ اللي ذكرته يخص {role} وقيمته {fmt(self.cost)} {unit}. المتبقي من رأس المال {equation}."
            if ar
            else f"Your stated cost for {role} was {fmt(self.cost)} {unit}. Remaining capital is {equation}."
        )


@dataclass(frozen=True)
class Snapshot:
    history: tuple[str, ...] = ()
    pending: str = ""
    expense: OpeningExpense | None = None
    receipt: str = ""
    break_even: str = ""

    def correction(self, question):
        text = normalize(question)
        if re.search(r"مشروع (?:جديد|تاني)|new (?:business|project)", text, re.I):
            return None
        if not self.break_even or not BREAK_EVEN_REQUEST.search(text):
            return None
        if not re.search(r"بدل|بقت?|بقي|تاني|نفس|instead of|changed|same|now", text, re.I):
            return None
        items = collect_amounts(question, [])
        if len(items) >= 3:
            return None

        def clarify():
            msg = (
                "حدّد البند اللي اتغيّر وقيمته القديمة والجديدة بنفس العملة والفترة."
                if re.search("[ء-ي]", text)
                else "Confirm the old and new values, currency and period for the changed input."
            )
            answer = calculated("", msg, "break_even")
            answer["route"] = "clarification"
            return answer

        if not items:
            return clarify()
        roles = break_even_roles(items[:1], 1)
        if len(roles) != 1:
            return clarify()
        role = next(iter(roles))
        last = json.loads(self.break_even)
        original = last["inputs"]
        code = last["currency"]
        cadences = last.get("cadences", {})
        if role not in original or any(
            a.time_unit
            or a.percent
            or a.installment_count
            or (a.currency and a.currency != code)
            or (a.cadence and a.cadence != cadences.get(role))
            for _, a in items
        ):
            return clarify()
        if len(items) == 2 and (
            not re.search(r"بدل|instead of", text, re.I) or items[1][1].value != Decimal(original[role])
        ):
            return clarify()
        rebound = []
        for name, value in original.items():
            number = items[0][1] if name == role else None
            rebound.append(
                (
                    1 if number else 2,
                    Amount(
                        number.value if number else Decimal(value),
                        number.literal if number else last["spans"][name],
                        code,
                        False,
                        number.context if number else "",
                        "",
                        cadences.get(name, ""),
                    ),
                )
            )
        plan = Plan(
            operation="break_even",
            intent="calculate",
            facet="cash",
            issue="none",
            operands={key: i for i, key in enumerate(original, 1)},
        )
        receipt = {}
        answer = calculated(*execute(plan, rebound, question, receipt=receipt), "break_even")
        if receipt:
            answer["calculation"] = receipt
        else:
            answer["route"] = "clarification"
        return answer

    def verified_result(self, question):
        if not self.receipt or not re.fullmatch(
            r"(?:what was the last result|show (?:the |my )?last calculation|repeat the calculation|"
            r"اخر (?:حساب|حسبه|نتيجه)(?: كانت? كام)?|وريني اخر حسبه|كرر الحسبه)[؟?.! ]*",
            normalize(question).strip(),
            re.I,
        ):
            return None

        calc = json.loads(self.receipt)
        ar = bool(re.search(r"[ء-ي]", question))
        unit = calc.get("unit") or calc.get("currency", "")
        label = "آخر نتيجة مؤكدة" if ar else "Last verified result"
        answer = calculated(f"{label} ({calc['kind']}) {calc['value']} {unit}.", "", "recall")
        answer["calculation"] = calc
        return answer

    def advance(self, question, answer):
        ctx = answer["context_update"]
        reset = answer.get("route") == "opening_budget" or re.search(
            r"مشروع (?:جديد|تاني)|new (?:business|project)", normalize(question), re.I
        )
        expense = None if reset else self.expense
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
        current = "" if reset else self.break_even
        if receipt and calc.get("kind") == "break_even":
            current = receipt
        return Snapshot(
            tuple(ctx["previous_questions"]), ctx["pending_clarification"], expense, receipt, current
        )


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
