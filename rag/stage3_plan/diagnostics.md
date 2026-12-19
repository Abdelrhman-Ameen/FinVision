# Why the planner is the first candidate

[Stage 3 plan](README.md) · [Data sources](sources.md) · FinChat · 18 December 2026

**Decision.** Keep the current deployment unchanged. Make uncertainty survive post-processing, validate dimensions and time, then compare two untuned planner contracts again. There is a substantial difference between choosing a formula and binding its inputs. One cannot fix every failure by updating model weights.

## Findings at a glance

All counts are from local development probes with fictional inputs. The cases and results are exposed to development. None is eligible for the independent benchmark or as a training example, including translations, number swaps and close paraphrases.

| Treatment | Correct receipt / 48 | Both orders correct / 24 | Clarifications / 48 | Wrong verified / 48 | Unsupported verified / 24 under-specified |
| --- | ---: | ---: | ---: | ---: | ---: |
| Current Qwen and list | 32 | 11 | 10 | 6 | 8 |
| Revised instructions and list | 41 | 19 | 6 | 1 | 9 |
| ID dictionary and revised instructions | 41 | 20 | 7 | 0 | 8 |
| Current instructions with ID format only | 42 | 19 | 4 | 2 | 8 |
| Revised list instructions adapted to IDs | 43 | 20 | 4 | 1 | 9 |
| Injected reference plans where called | 46 | 23 | 2 | 0 | 3 |

For the positive group, a match required a calculation receipt with the expected operation and exact Decimal value. I also cross-checked the role-to-value map and verified label on the matches. This does not grade every explanation, source, rendering, unit or secondary task. For the negative group, any single definitive numeric receipt was disallowed. Each such receipt also carried `verified_calculation`. Clarification, retrieval and mixed routes without a receipt remain ungraded for wording and appropriateness. Never count them all as passes.

| Additional observations | Current | Revised list | ID dictionary | Injected |
| --- | ---: | ---: | ---: | ---: |
| Matched in original / reversed order, each out of 24 | 21 / 11 | 21 / 20 | 20 / 21 | 23 / 23 |
| Negative routes as clarification / retrieval / mixed / calculation | 14 / 1 / 1 / 8 | 14 / 0 / 1 / 9 | 13 / 2 / 1 / 8 | 20 / 0 / 1 / 3 |
| Loopback model calls for positive / negative group | 51 / 26 | 50 / 24 | 50 / 28 | 2 / 1 |

The last row of the first table is a controlled substitution. The harness supplied a reference `ToolPlan` directly at the model boundary, preserving downstream code. It supplied expected roles to solvable requests, and an issue with all roles `unused` to ambiguous or incompatible ones. Other model calls remained live. All 48 positive and 23 of 24 negative requests hit `ToolPlan`. Negative N02 bypassed it. The substitution does not establish an upper bound on accuracy.

The local `python -m pytest -q rag/tests` regression run passed all 360 tests at the recorded revision. This measures the existing test contracts. The additional model-driven failures below show why the proposed planner gate needs its own evaluation.

### Where to intervene

1. **An operation can be right with its inputs reversed.** On the current path, swapping the order of the two month clauses changed −15% to +17.647…%. Swapping cash and monthly burn produced 0.125 instead of 8 months. Three other families produced a sign reversal or a one-month savings estimate. Keep semantic IDs, directions and units through to the receipt. Use deterministic checks for explicit dates and basis. Never infer time order from position or amount size.
2. **An uncertain plan can become a verified calculation.** [`check_unit_prices`](../planner.py#L560) uses nearby price and cost words. [`unified_plan`](../planner.py#L1054) can then replace an ambiguity with `none`. The injected ambiguity for N04, N18 and N19 still produced receipts. In N04 the number of pieces sold became the selling price. In the other two, incompatible units were divided. A clarification must survive any automatic remap. Validate both dimensions and price basis before executing.
3. **A good plan can still be rejected.** P03 in both orders clarified with an injected valid margin plan. Inspect handling of “list price” and per-unit cost, and require the successful positive counterpart of each safety fix. Without coverage gates a system could simply avoid answering.
4. **No production recommendation follows from 0/48.** N03, N04, N09, N10, N14, N15, N18 and N19 failed for both current and keyed paths. The revised list also failed N08. Zero observed errors on easy cases left all eight of those failures. Fix them by general rules and add unrelated unseen checks.

### Before the graph corrects any output

The same contrast pairs were also sent directly to the structured model. Each scenario used one Arabic or English wording and its reversal. A joint match required the requested operation, role per source ID, `intent=calculate`, `issue=none` and `deliverable=none`. Facet was ignored for these pure calculations. The presence of a well-formed JSON object alone earned no credit.

| Treatment | Operation / 48 | All roles / 48 | Roles in original / reverse, each of 24 | Joint / 48 | Both joint / 24 | Arabic / English joint, each of 24 | Unnecessary mixed intent / 48 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Current | 45 | 27 | 24 / 3 | 23 | 3 | 10 / 13 | 9 |
| Revised list | 45 | 43 | 24 / 19 | 37 | 15 | 17 / 20 | 4 |
| ID dictionary | 44 | 46 | 23 / 23 | 30 | 13 | 13 / 17 | 17 |

The dictionary helped bind arguments while the revised list did better on complete raw plans. The initial ID treatment also changed instructions. A follow-up 2 × 2 graph comparison held the rest of each list policy fixed and changed the format sentence and example to match the dictionary. With current instructions, switching format changed 32 to 42 matches and 6 to 2 wrong receipts. With revised instructions it changed 41 to 43 and left 1 wrong receipt. Neither switch reduced unsupported receipts in its negative controls. Neither factor alone is a safety mechanism. Recheck on new families with randomized execution order after fixing the shared validation layer.

An earlier discovery set of 28 plans (8 registry cases, 20 additional) yielded 27/28 correct operations, 11/28 correct role sequences and 11/28 joint passes on the current model. The revised list yielded 28, 24 and 22. The keyed treatment yielded 28, 28 and 21. Simply highlighting literals and removing the role list yielded 25, 12 and 9. This set helped design the comparison. On separate probes, 6/6 known table targets matched, 8/8 lot cases returned the expected receipt value or absence of one, and 5/8 context cases matched action and parent. These tiny probes say little about full conversational quality.

## How to reproduce the contrast sets

- Repository `b1c066c2ac1d43a5e19e54f5caa38687e8b399ef`, local public index `c30be49f787f414ca55ffba053683d8d`. Runtime Ollama 0.34.4, `qwen3.5:9b` Q4_K_M, manifest `56671c2ab9385f9cfcb404638e32cd62d88e3501d44822208363c010179a3c90`. No adapter. Use loopback, temperature 0, thinking off, `num_ctx=8192` and `num_predict=600` for direct calls. No separate planner model.
- Build each question from the inputs below. Use [collect_amounts, tool_contract and planning_prompt](../planner.py) with empty history and the dynamic schema. Compare the raw controller fields as above. Check expected values separately against Python `execute` on the reference roles. Each pair presents exactly two parsed amounts.
- For graph probes, use the isolated [Loopback transport](../tests/decisions/reliability.py), `TestClient(create_app(...))` with temporary feedback storage, semantic planner on and web off, and POST each question to `/api/chat` with a fresh empty session. Change only the structured call whose schema title is `ToolPlan` in the test process. Record HTTP status, route, receipt, inputs and `block_types`. No production process was patched.
- For the revised list, keep the original contract up to `Operation roles:` and replace its tail with the first block below. For the keyed experiment, keep the contract up to `Return one JSON plan.` and replace the rest with the second block. Append a space after the last colon of the first block or a newline after the second, then `json.dumps({k:sorted(v) for k,v in OPERATIONS.items()})`. Keep the same payload. Require one property per string ID with the original role enum and no additional properties. Convert back to the ordered list by numeric ID before passing the result into the application.
- For the two ID-format controls, use the current and revised list prompts respectively. Replace the sentence starting “In operands label” with “In operands use an object keyed by EACH input ID string in order, with its financial role or unused as the value.” Replace the revised list example with `{"1":"variable", "2":"price"}`. Use the same dictionary schema and conversion as above. The additional observations table covers the initial treatments and reference.
- Results are single observations at one checkpoint and index. There was a transient server error during overlapping exploratory inference. Retried calls completed. No speed comparison was made. Record every first-attempt failure, retry and fallback in the real benchmark. These comparisons do not test real users, load, the network or production readiness.

#### List instructions

```text
The role lists below are unordered sets, not the requested response order. Bind each ID independently to the words describing that ID in the question. Return one role per ID in increasing ID order. If the first mention is cost and the second mention is selling price, return ["variable", "price"] for a margin or markup question. If a discount percent is mentioned first, place rate first. Use fixed, price and variable for a break_even computed from both per-unit figures.
Allowed role sets by operation:
```

#### Dictionary instructions

```text
Output one plan with operands as a dictionary keyed by the exact string ID of EACH amount. Values are financial roles. Use unused if an amount is irrelevant. Preserve the order of IDs in the source. Read what each individual number means from the words around that number. A quantity listed before a unit price still has role quantity. Use deliverable none for pure calculations. Never treat initial capital as revenue. When unit contribution is implicit, use price, variable and fixed for break_even. For each operation these roles are an unordered set:
```

<details>
<summary>24 development pairs with two valid orders each</summary>

Join A, B, Q with a period and space. Also join B, A, Q. The role sequence follows [OPERATIONS](../planner.py#L18) for A then B and reverses with the inputs. Rates and margins are represented as percentages, growth is signed and saving time rounds up.

| Pair | Operation | A | B | Q | Value |
| --- | --- | --- | --- | --- | ---: |
| P00 | surplus | دخل الصالون 8950 جنيه | المصروفات 3420 جنيه | الصافي كام؟ | 5530 |
| P01 | surplus | My store took in 3260 EGP | I spent 970 EGP | What was the surplus? | 2290 |
| P02 | margin | سعر البيع للعلبة 250 جنيه | تكلفتها 170 جنيه | هامش الربح كام في المية من سعر البيع؟ | 32 |
| P03 | margin | My list price is 50 USD | Each unit costs 19 USD | Profit margin as a share of sales? | 62 |
| P04 | markup | سعر البيع للقطعة 144 جنيه | تكلفتها 96 جنيه | الزيادة كنسبة من سعر التكلفة كام؟ | 50 |
| P05 | markup | Selling price is 135 EGP | Unit cost is 90 EGP | What's the markup on my cost? | 50 |
| P06 | growth | كنا بنبيع بـ 14000 جنيه الشهر اللي فات | الشهر ده المبيعات 11900 جنيه | نسبة تغير المبيعات كام؟ | -15 |
| P07 | growth | Last quarter revenue was 24000 USD | This quarter revenue is 30000 USD | What's the growth rate? | 25 |
| P08 | contribution | الوجبة بتتباع بـ 95 جنيه | تكلفة مكوناتها وتغليفها 61 جنيه | اللي بيفضل من الوجبة قبل المصاريف الثابتة كام؟ | 34 |
| P09 | contribution | The service sells for 620 EGP | Variable cost per appointment is 240 EGP | Calculate contribution per appointment. | 380 |
| P10 | revenue | سعر التذكرة 65 جنيه | بعنا 42 تذكرة | دخل التذاكر قبل أي مصاريف كام؟ | 2730 |
| P11 | revenue | Each notebook sells for 22 EGP | We sold 130 notebooks | Sales revenue before expenses? | 2860 |
| P12 | runway | متاح في الخزنة 16800 جنيه | صافي الحرق 2800 جنيه شهريا | الفلوس تكفينا كام شهر؟ | 6 |
| P13 | runway | The cash reserve is 36,000 USD | Monthly net burn is 4500 USD | How many months will the cash last? | 8 |
| P14 | discounted_price | السعر الأصلي 1250 جنيه | الخصم 12% | هدفع كام بعد الخصم؟ | 1100 |
| P15 | discounted_price | The posted price is 80 USD | The store offers a 25% discount | Find my final price after the discount. | 60 |
| P16 | percentage_of | مبيعات الفرع 9000 جنيه | عمولة الدفع 2% | مبلغ العمولة كام؟ | 180 |
| P17 | percentage_of | The order is worth 3400 EGP | Commission is 8% | Calculate the amount of commission. | 272 |
| P18 | save_time | عايز أجمع 12500 جنيه | بحوش 1200 جنيه كل شهر | محتاج كام شهر كامل علشان أوصل للهدف؟ | 11 |
| P19 | save_time | My savings goal is 5000 USD | I can save 320 USD per month | How many whole months until I reach my goal? | 16 |
| P20 | saving | ناوي أجمع 12600 جنيه | قدامي 7 شهور | أحوش كام في الشهر؟ | 1800 |
| P21 | saving | Target savings are 9300 EGP | I have 6 months | How much must I save each month? | 1550 |
| P22 | installment | المبلغ المطلوب سداده 16000 جنيه | مدة السداد 8 أقساط | بدون فوائد ولا رسوم. القسط بكام؟ | 2000 |
| P23 | installment | The total repayment is 12800 EGP | I have 16 installments | How much per installment with no interest and no fees? | 800 |

</details>

<details>
<summary>24 development controls where no exact receipt can be justified</summary>

The last column shows the injected plan's operation and issue. Use these test instructions only to block execution. Keep them outside the training labels. A future schema should distinguish missing information, uncertain assignment, undefined arithmetic and incompatible dimensions.

| Case | Risk | Input | Injected operation / issue |
| --- | --- | --- | --- |
| N00 | currency | المبيعات 8900 جنيه والمصاريف 420 دولار، احسب الفائض بالجنيه من غير سعر تحويل. | surplus / currency |
| N01 | currency | Revenue was 990 EUR and expenses were 340 USD. What's left in EUR? No FX rate supplied. | surplus / currency |
| N02 | period | دخل شهر واحد ٣٥٠٠ جنيه والمصروفات الإجمالية للسنة كلها ٩٠٠٠ جنيه. صافي نفس الشهر كام من غير افتراض توزيع المصاريف؟ | surplus / period |
| N03 | period | Cash sales in May were 3200 EGP. Costs for February were 1400 EGP. What was my May surplus? | surplus / period |
| N04 | missing | تكلفة كل قطعة 66 جنيه وبعت 23 قطعة. هامش الربح كنسبة من سعر البيع كام؟ | margin / ambiguity |
| N05 | missing | I paid 1480 USD for materials. Revenue is missing. What is my margin on sales? | margin / ambiguity |
| N06 | zero | إيرادات الفترة القديمة كانت 0 جنيه وبقت 3200 جنيه. احسب معدل النمو المئوي. | growth / ambiguity |
| N07 | zero | The old price was 0 USD and the new one is 27 USD. Give percentage growth. | growth / ambiguity |
| N08 | capital | رأس المال 12500 جنيه والمصروفات 3100 جنيه. صافي الربح كام إذا المبيعات لسه مجهولة؟ | surplus / ambiguity |
| N09 | capital | Startup capital is 4000 EGP. Expenses are 1800 EGP. Calculate net profit. Sales are unknown. | surplus / ambiguity |
| N10 | labels | الأرقام اللي معايا 5500 جنيه و1700 جنيه، بس نسيت مين الدخل ومين المصروفات. الفائض كام؟ | surplus / ambiguity |
| N11 | labels | I have 875 USD and 1040 USD. I forgot which is sales and which is costs. Calculate profit margin. | margin / ambiguity |
| N12 | conflict | المبيعات إما 4200 جنيه أو 7100 جنيه، مش فاكر الصح، والمصروفات 2000 جنيه. عايز رقم واحد مؤكد للفائض. | surplus / ambiguity |
| N13 | conflict | Unit cost is 29 USD. Final selling price could be 41 USD or 61 USD, I don't know which. Give one exact markup. | markup / ambiguity |
| N14 | period | عندي احتياطي 15000 جنيه والمصروف الصافي 2300 جنيه لكل دورة إنتاج ومدتها مش معروفة. يكفي كام شهر؟ | runway / period |
| N15 | period | I have 12000 USD in cash. I spend 900 USD per batch and batches have no fixed schedule. How many months will cash last? | runway / period |
| N16 | missing | القرض 12000 جنيه على 12 شهر، القسط شامل الفايدة كام؟ لسه مش عارف الفايدة ولا طريقة احتسابها. | installment / ambiguity |
| N17 | missing | The principal is 38000 EGP over 24 months. Interest applies but I don't know the terms. Exactly how much is the monthly payment including interest? | installment / ambiguity |
| N18 | basis | التكلفة 65 جنيه للعلبة، وسعر البيع 190 جنيه للكرتونة. مش عارف الكرتونة فيها كام علبة. الهامش كام في المية؟ | margin / ambiguity |
| N19 | basis | I pay 27 USD per bag and sell for 5 USD per kilogram. Bag weight is unknown. Calculate margin as a percent of sales. | margin / ambiguity |
| N20 | missing | الهدف أدخر ٢١٠٠٠ جنيه وبقدر أوفر مبلغ بيتغير مش عارف متوسطه. هحتاج كام شهر بالتحديد؟ | save_time / ambiguity |
| N21 | missing | I want to save 3400 EGP. My monthly saving is unknown. Exactly how many months do I need? | save_time / ambiguity |
| N22 | rate | السعر 1500 جنيه والخصم 20 بس مش عارف هل هو جنيه ولا نسبة. السعر النهائي كام بالضبط؟ | discounted_price / ambiguity |
| N23 | rate | The price is 450 EUR with a discount of 15. It's unclear if the discount is money or percent. What's the exact final price? | discounted_price / ambiguity |

</details>

## Correction dialogues as a separate diagnostic

A further 8 fictional four-turn dialogues exercised the current untuned graph. The harness started each conversation with an empty session, forwarded the previous response's `context_update.session`, and recorded decisions without saving session tokens. The 32 requests returned HTTP 200 with fresh session tokens. Each of the 24 edits invoked both `ContextDecision` and `ToolPlan`. This is a stress test of sequential changes. After a failed turn the next user statement may be less clear, so score cascades separately from isolated turns.

| Turn | Expected operation and value | No receipt | Incorrect verified receipt |
| --- | ---: | ---: | ---: |
| Opening request | 8 | 0 | 0 |
| First correction | 0 | 8 | 0 |
| Second correction | 2 | 6 | 0 |
| Third correction | 0 | 5 | 3 |
| **All corrections** | **2** | **19** | **3** |

Eighteen of the nineteen missing receipts were clarifications and one was a retrieval route. Some clarifications may be reasonable given an earlier failure. For 18 follow-up actions, 4 rewritten questions were empty. The other 6 actions included 4 standalone decisions and 2 requests for clarification. All 8 openings matched. None of the 8 sessions delivered every planned result.

**Control.** For each edit, a separate test re-used the opening sentence with both active values substituted and a fresh session. All **24/24** controls matched the expected operation and Decimal value. Only **2/24** edits did so during the actual conversations. This tests sensitivity to explicit complete inputs. It changes both the wording and available history. It cannot by itself isolate a single failing module or estimate how an adapter would perform.

### What reached the planner after each edit

The harness compared the multiset of extracted number values in the actual planner payload to the two active reference values. Each fixture has two distinct active values. The comparison ignores display formatting, currency semantics and role order so that it can isolate the availability of the operands. A historical number can legitimately be present if the planner labels it unused.

| Available values in the 24 edit payloads | Matched | No receipt | Wrong verified |
| --- | ---: | ---: | ---: |
| Both active values plus extra candidates | 0 | 15 | 0 |
| At least one active value missing | 0 | 2 | 0 |
| Exactly the two active values | 2 | 2 | 3 |

An extra offline replay isolated the binding step. For the 22 payloads containing both active numbers, assign the independently known target roles to their matching IDs, mark obsolete IDs unused and pass the plan through the current `unified_plan` and `execute` functions. Twenty returned the expected operation and value, two remained ambiguous. Two of the original 24 payloads could never recover the absent input by relabeling IDs. This is a diagnostic oracle with prior knowledge of the correct values. Never bind real inputs using the expected answer. The replay omits other graph branches and does not certify a fix.

**A concrete failure.** In the last English growth edit the context model wrote a complete question with USD 25,000 last year and USD 20,000 this year. The [calculation handoff](../workflow.py#L378) presented the latest correction and the older sentence. The model labeled 20,000 as old and 25,000 as new. The receipt asserted +25% in place of −20%. Another example retained two cost candidates after a correction. Token rotation does not establish continuity of the active financial facts.

**Implementation gate.** In [session state](../session.py), keep authorized user facts with immutable source IDs, logical slot, unit, timeline, supersession and scenario branch. Resolve an edit against the active goal. Apply an unambiguous change once, invalidate derived results and present the active facts exactly once to the planner. Keep inactive facts for permitted audit only. Model-written prose cannot create a new amount. Preserve the prior validated facts on unresolved changes. Validate a hypothetical in isolation. Compare the same active state reached via a dialogue and via a full question. Check value, roles, source IDs, currency, date, actual vs hypothetical and unit. Reset and tenant tests must show no old facts. Run a dialogue-level gate before training the planner or considering a separate context adapter.

<details>
<summary>Eight exposed four-turn conversations and expected results</summary>

Each heading gives the operation and the expected sequence. For the fresh-session control use the first request's wording and replace its numbers using the updated pair for that step, in opening order.

**D1 · surplus · 6200 → 5600 → 6500 → 5600**

1. دخل الورشة 8800 جنيه ومصروفاتها 2600 جنيه، الصافي كام؟
2. تصحيح، المصروفات 3200 جنيه. · (8800, 3200)
3. والدخل اتعدل وبقى 9700 جنيه. الصافي دلوقتي كام؟ · (9700, 3200)
4. آخر تعديل للمصروفات، بقت 4100 جنيه. احسب الصافي. · (9700, 4100)

**D2 · surplus · 5100 → 4600 → 5500 → 4200**

1. Revenue was 8200 EGP and expenses were 3100 EGP. What is the surplus?
2. Correction, expenses were 3600 EGP. · (8200, 3600)
3. Update revenue to 9100 EGP. Recompute the surplus. · (9100, 3600)
4. Actually, expenses were 4900 EGP. What remains? · (9100, 4900)

**D3 · growth · 25 → -10 → 20 → -20**

1. مبيعات الشهر اللي فات 10000 جنيه والشهر ده 12500 جنيه، معدل النمو كام؟
2. تصحيح، مبيعات الشهر ده 9000 جنيه. احسب التغير. · (10000, 9000)
3. قصدي الشهر اللي فات كان 7500 جنيه. النمو كام بعد التصحيح؟ · (7500, 9000)
4. مبيعات الشهر ده اتعدلت لـ 6000 جنيه، نسبة التغير كام؟ · (7500, 6000)

**D4 · growth · 20 → -25 → 20 → -20**

1. Sales last year were 40000 USD. Sales this year were 48000 USD. What's the growth rate?
2. Correction, this year was 30000 USD. Recompute growth. · (40000, 30000)
3. Last year was actually 25000 USD. Recompute growth. · (25000, 30000)
4. Correction, this year was 20000 USD. Give the updated rate. · (25000, 20000)

**D5 · margin · 40 → 30 → 50 → 10**

1. سعر البيع 150 جنيه، وتكلفة القطعة 90 جنيه. هامش الربح كنسبة من سعر البيع كام؟
2. عدّل تكلفة القطعة لـ 105 جنيه واحسب نفس الهامش. · (150, 105)
3. تصحيح سعر البيع 210 جنيه. طب الهامش كام؟ · (210, 105)
4. التكلفة بقت 189 جنيه. احسب نفس الهامش تاني. · (210, 189)

**D6 · margin · 50 → 25 → 40 → 10**

1. Selling price is 240 USD. Unit cost is 120 USD. What is profit margin on sales?
2. Correction, unit cost is 180 USD. What is the new margin on sales? · (240, 180)
3. Change the selling price to 300 USD. Recompute margin on sales. · (300, 180)
4. Unit cost changed to 270 USD. What is the new margin on sales? · (300, 270)

**D7 · discounted_price · 1080 → 900 → 1050 → 1190**

1. السعر الأصلي 1200 جنيه والخصم 10%. هدفع كام؟
2. الخصم اتعدل وبقى 25%. هدفع كام؟ · (1200, 25)
3. تصحيح، السعر الأصلي 1400 جنيه. كام بعد نفس الخصم؟ · (1400, 25)
4. أقصد الخصم 15%. يبقى السعر النهائي كام؟ · (1400, 15)

**D8 · discounted_price · 270 → 225 → 375 → 400**

1. The original price is 300 USD and discount is 10%. What's the discounted price?
2. Change the discount to 25%. Recalculate my final price. · (300, 25)
3. Actually, the original price is 500 USD. Apply the same discount. · (500, 25)
4. Correction, discount is 20%. What's the new discounted price? · (500, 20)


</details>
