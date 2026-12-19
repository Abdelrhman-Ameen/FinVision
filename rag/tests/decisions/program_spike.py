"""Isolated planning comparison. Supply a local JSON list of {question,target} pairs.
Scalar arithmetic only, independent of production validation. Never execute generated code.
"""

import asyncio
from collections import Counter
from decimal import Decimal, ROUND_CEILING
import json
from pathlib import Path
import sys
from time import monotonic

import httpx

from rag.facts import extract_facts
from rag.generation import Ollama, GenerationProblem
from rag.settings import Settings
from rag.tests.decisions.reliability import Loopback


def apply(op, a, b):
    return {
        "add": lambda: a + b,
        "sub": lambda: a - b,
        "mul": lambda: a * b,
        "div": lambda: a / b,
        "ceil": lambda: a.to_integral_value(rounding=ROUND_CEILING),
        "less": lambda: a * (1 - b),
        "plus": lambda: a * (1 + b),
        "needed": lambda: (a / b).to_integral_value(rounding=ROUND_CEILING),
    }[op]()


def grade(kind, reply, values):
    ops = {"add", "sub", "mul", "div", "ceil"}
    if kind == "typed":
        ops.update(("less", "plus", "needed"))

    def execute(node):
        if isinstance(node, str):
            return values[node]
        op, a, b = node
        if op not in ops:
            raise ValueError
        return apply(op, execute(a), execute(b))

    program = reply["program"]
    if kind == "nested":
        return execute(program)
    for i, node in enumerate(program, 1):
        if len(node) != 3 or not all(isinstance(x, str) for x in node):
            raise ValueError
        values[f"t{i}"] = execute(node)
    return values[f"t{len(program)}"]


async def main(path):
    cfg = Settings.load()
    assert cfg.provider == "ollama" and "qwen" in cfg.model.lower()
    cases = json.loads(Path(path).read_text(encoding="utf8"))
    results = Counter()
    async with httpx.AsyncClient(transport=Loopback(cfg.ollama_url, False)) as client:
        planner = Ollama(cfg.ollama_url, cfg.model, client)
        for i, case in enumerate(cases):
            facts = extract_facts(case["question"])
            values = {f.span_id: f.value / 100 if f.role == "ratio" else f.value for f in facts}
            prompt = json.dumps(
                [case["question"], {k: str(v) for k, v in values.items()}], ensure_ascii=False
            )
            for kind in ("nested", "flat", "typed"):
                start = monotonic()
                spec = (
                    'Nested JSON expression e.g. ["add",["mul","s1","s2"],"s3"].'
                    if kind == "nested"
                    else 'Flat JSON list of steps e.g. [["mul","s1","s2"],["add","t1","s3"]]. Results t1,t2,... Return final step.'
                )
                if kind == "typed":
                    spec += " Also use less(a,b)=a*(1-b), plus(a,b)=a*(1+b), needed(a,b)=ceil(a/b)."
                atom = {"type": "string", "enum": list(values) + [f"t{j}" for j in range(1, 13)]}
                operations = ["mul", "div", "sub", "add", "ceil"] + (
                    ["less", "plus", "needed"] if kind == "typed" else []
                )
                triple = dict(
                    type="array",
                    minItems=3,
                    maxItems=3,
                    items={"type": "string", "enum": operations + atom["enum"]},
                )
                program = dict(type="array", minItems=1, maxItems=12, items=triple)
                if kind == "nested":
                    program = dict(
                        type="array", minItems=3, maxItems=3, items={"oneOf": [atom, {"type": "array"}]}
                    )
                schema = dict(type="object", properties={"program": program}, required=["program"])
                if kind == "nested":
                    atom["enum"] = list(values) + ["mul", "div", "sub", "add", "ceil"]
                system = (
                    "Plan the requested result, never invent constants. Use only IDs from the dictionary. "
                    "Rates already fractions. Each node is [op,left,right]. add,sub,mul,div,ceil(repeat operand). "
                    "Return a program array. " + spec
                )
                result = "invalid"
                try:
                    raw = await planner.structured(system, prompt, schema)
                    value = grade(kind, json.loads(raw), values.copy())
                    result = (
                        "match" if abs(value - Decimal(str(case["target"]))) < Decimal(".005") else "wrong"
                    )
                except (
                    ArithmeticError,
                    ValueError,
                    KeyError,
                    TypeError,
                    GenerationProblem,
                    RecursionError,
                ) as exc:
                    result = type(exc).__name__
                results[kind, result] += 1
                print(i + 1, kind, result, round(monotonic() - start, 2), flush=True)
    print(results)


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1]))
