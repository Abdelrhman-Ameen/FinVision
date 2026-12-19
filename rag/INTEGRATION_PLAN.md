# FinVision integration plan

**Status** · Local proposal for team review. No implementation or release sign-off is implied. The [MVP contract](../contracts/openapi.json), [examples](../contracts/examples.json), [architecture](../docs/architecture.md) and [requirements](../docs/requirements.md) take precedence. Keep the four v1 routes unchanged for the first demo.

## First milestone

A founder edits a dated EGP schedule, sees when cash crosses the safety floor, previews a single reversible change, cancels or confirms, and compares the recalculated path. This must work from a fresh local build with networking and inference disabled. The research tab and optional public context fail independently. Full chat follows its own evidence gates.

**Repository check.** At review, `main` was `c636f4b`. The three team heads pointed to `b0c202a`. This says nothing about unpublished work. Start integration from current main in an isolated worktree, bring each team branch up to date without rewriting shared history, and keep the existing local FinChat working tree separate. Do not merge research artifacts or the entire local RAG diff as a shortcut. The local [private graph](private_graph.py) and its tests are outside that main snapshot.

**Branch handoff.** The team heads were 18 commits behind main with no unique commits at review. Recheck before syncing. The ML research head had seven unique commits and lacked 28 from main. Preserve it as the provenance reference and package reviewed serving files separately. The local FinChat head was 17 commits ahead of main with additional working-tree changes. Neither a team checkout nor a checkout of main can be assumed to have the private verifier. AB-03 must carry independently derived expected results and must run without importing FinChat. Only run the optional private parity check in a build containing both libraries.

## Architecture and boundaries

```mermaid
flowchart TD
    UI[Ahmed · dashboard] --> API[Ahmed · FastAPI v1]
    API -->|validated monthly schedule| Cash[Abdelrhman · cash and actions]
    API -->|allowlisted historical ID| Bench[Tarek · research adapter]
    API -->|topic and year| Public[Abdelrhman · reviewed public evidence]
    UI -->|preview and confirm| API
    Profile[Reviewed company JSON] --> Scope[Private company selection]
    Scope --> Cells[Local source cells and ratios]
    Scope -->|confirmed schedule only| Cash
    Cash -->|private request only| Verify[Independent path verification]
    Verify --> Local[Local private response]
    Cells --> Local
    Chat[Public FinChat] --> Goals[Goals and prerequisites]
    Goals --> Math[Typed financial expressions]
    Goals --> Public
    Math --> Join[Coverage and claim checks]
    Public --> Join
    Join --> Reply[Answer or clarification]
    Daily[Separate dated synthetic ledger] --> Payroll[Tarek · offline payroll study]
    Payroll --> Replay[Counterexample and replay]
```

The diagram shows component access. The monthly path is never a training feature, a company risk estimate or a payroll guarantee. Historical scores cannot trigger actions. Calling the same pure function from two adapters does not authorize sharing their state. Keep LangGraph inside FinChat.

| Interface | Accepted inputs and owner | Output and failure behavior |
| --- | --- | --- |
| `GET /api/v1/health` | Ahmed | Report actual mode and capabilities. A missing research bundle or evidence source must leave cash available. |
| `POST /api/v1/analysis` | Ahmed validates and calls Abdelrhman's pure `analyze(request)` | Live baseline, scenario and ordered actions. Enforce size limits, invalid-field errors and unavailable responses per OpenAPI. No fallback to a fixture in live mode. |
| `GET /api/v1/benchmark/{sample_id}` | Ahmed calls Tarek's local adapter with an allowlisted historical ID | Return a versioned held-out example with scope and limitations, 404 for unknown IDs or 503 if withheld or unavailable. No uploaded features or company identifiers here. |
| `GET /api/v1/evidence` | Ahmed passes a validated Egyptian topic and year to Abdelrhman's evidence adapter | Only `inflation` or `gdp_growth` with dated sources. Invalid requests return 422. Disabled or unavailable evidence returns 503. This endpoint does not implement general chat. |
| Local `/api/company/evidence` | Existing FinChat prototype, separately scoped | Inject the live analyzer only after contract parity. Return verified summaries or a scoped missing/unavailable state. Never pass raw profiles to public chat. |
| Local `/api/chat` | Existing FinChat prototype | Free-form questions, conditional explanations and supported evidence. No access to company objects or automatic execution of proposed changes. |

## Parallel delivery

Use the [existing issues](https://github.com/Abdelrhman-Ameen/FinVision/issues) instead of creating duplicate work. Each column is a person's recommended order. Rows describe handoffs, not a requirement to wait for other columns.

| Handoff | Abdelrhman | Ahmed | Tarek |
| --- | --- | --- | --- |
| Start independently | [AB-01](https://github.com/Abdelrhman-Ameen/FinVision/issues/19) freeze cash examples and implement pure simulation | [AH-01](https://github.com/Abdelrhman-Ameen/FinVision/issues/17) design all flows in Stitch and [AH-02](https://github.com/Abdelrhman-Ameen/FinVision/issues/16) serve contract fixtures | [TM-01](https://github.com/Abdelrhman-Ameen/FinVision/issues/18) audit target, splits, transforms and source versions |
| Produce runnable outputs | [AB-02](https://github.com/Abdelrhman-Ameen/FinVision/issues/22) package action rules with analysis | [AH-03](https://github.com/Abdelrhman-Ameen/FinVision/issues/20) React inputs, charts, review and unavailable states | [TM-02](https://github.com/Abdelrhman-Ameen/FinVision/issues/21) compare candidates and [TM-03](https://github.com/Abdelrhman-Ameen/FinVision/issues/24) package one approved adapter or abstention |
| Live integrations | [AB-03](https://github.com/Abdelrhman-Ameen/FinVision/issues/23) independently verify cash and actions, then [AB-04](https://github.com/Abdelrhman-Ameen/FinVision/issues/25) prepare bounded evidence and local build | [AH-04](https://github.com/Abdelrhman-Ameen/FinVision/issues/26) use AB-02, then [AH-05](https://github.com/Abdelrhman-Ameen/FinVision/issues/29) use TM-04 and check evidence off or enabled | [TM-04](https://github.com/Abdelrhman-Ameen/FinVision/issues/27) hand off parity fixtures, then [TM-05](https://github.com/Abdelrhman-Ameen/FinVision/issues/30) review claims |
| Acceptance | [AB-05](https://github.com/Abdelrhman-Ameen/FinVision/issues/28) collect release evidence | Verify browser and provider failure paths | Reproduce benchmark or withhold it. Keep [TM-06](https://github.com/Abdelrhman-Ameen/FinVision/issues/32) through [TM-08](https://github.com/Abdelrhman-Ameen/FinVision/issues/34) separate from the MVP |

**Critical path.** Deliver AB-01 and AB-02 before expanding FinChat. AH-04 needs AB-02 for live behavior. AH-05 needs TM-04 for the benchmark handoff, which can document unavailability. Enabled evidence needs AB-04. Fixture work, UI design and model evaluation can all proceed before those handoffs. Collect [QA-01](https://github.com/Abdelrhman-Ameen/FinVision/issues/31) evidence throughout.

## Cash handoff and first acceptance test

1. Validate 1–12 consecutive months, a one-based start within the horizon, integer piastres, signed basis points and disjoint payment slices whose sum cannot exceed payments. Reject invalid inputs before suggesting actions. Zero, negative balances and a close exactly at the floor need distinct tests.
2. Compute independent baseline and scenario paths. Conserve total receipts including amounts deferred beyond the horizon. Round each signed adjustment separately to the nearest piastre, ties away from zero. Report the first close below the floor and the largest shortfall.
3. Return stable, deduplicated actions with computed evidence. Use only `review_collection_timing`, `review_eligible_payments` and `monitor_safety_floor`. Respect the permitted patch fields. Do not invent expected savings. A preview changes a copy, cancel restores the original, and confirmation resubmits the whole validated request. Discard a stale preview after any input edit.
4. Independently replay the cash flows. Keep `verify_path` separate from the production implementation. Compare exact values across the library, HTTP response, browser and optional private adapter. Use deliberately corrupted closing balances and deferred totals as negative controls.

**Reference case in EGP** · The contract stores these amounts in integer piastres. For the third row apply only `collection_delay_months = 0` to the supplied scenario. Retain the eligible-payment and FX adjustments.

| Case | January | February | March | First breach | Peak gap | Deferred |
| --- | ---: | ---: | ---: | --- | ---: | ---: |
| Baseline | 450,000 | 370,000 | 380,000 | None | 0 | 0 |
| Supplied scenario | 450,000 | 127,500 | 95,000 | February | 105,000 | 300,000 |
| Confirmed change | 450,000 | 377,500 | 395,000 | None | 0 | 0 |

The first two rows are synthetic contract examples. The third is a derived test expectation checked with the local verifier. The EGP 300,000 difference is collection timing within the horizon. The first breach and the peak gap occur in different months. Test that the UI labels them correctly. No live dashboard or production engine was exercised in deriving this table.

## Research and private company gates

- At `5aa0c07` the [research feature sets](https://github.com/Abdelrhman-Ameen/FinVision/blob/5aa0c0703fd3edec59060fa9defb8b8df5226815/ML/Reports/feature_availability/approved_feature_sets.json) match [the importer's ordered IDs and names](../src/financial_import/tiers.json) for 12, 25, 40 and 52 inputs. The mapping is provisional. Confirm units, period, scale, feature formulas and preprocessing with known rows before enabling inference. In particular, verify the monetary scale for working capital and log assets.
- Keep the 62-feature model as a separate reference. Tier 2 precision was 0.065844 on the [reported test set](https://github.com/Abdelrhman-Ameen/FinVision/blob/5aa0c0703fd3edec59060fa9defb8b8df5226815/ML/Models/financial_distress_models_comparison.json). Keep it out of founder decisions. Do not automatically approve tiers 3–5 or select a winner using the exposed test scores.
- Freeze the split and validation-only decision rule. Compare against prevalence and logistic regression. Report PR-AUC, calibration, precision, recall, support and uncertainty. If prior test inspection informed selection, reserve a new untouched evaluation before claiming independent performance. Verify bundle hashes, versions, order and offline prediction parity. Show local explanations only when verified for that record. Label global explanations explicitly.
- In v1, serve historical Polish samples only. Private company scoring requires a separately reviewed contract, applicability evidence and explicit abstention behavior. No cash-to-risk conversion, SHAP causal claims or Egyptian bankruptcy probabilities.
- For future [company profiles](../docs/company-profile.md), preserve cell references and unmapped fields. Require a reviewed monthly schedule and explicit conversion from source units to EGP piastres. Do not divide annual accounts into months. The private adapter checks the next month, currency and opening balance when available. Require user confirmation if the opening balance cannot be reconciled. Reject inconsistent profiles before external or model calls.
- Test two companies and two sessions with unique synthetic markers. Check zero marker occurrences in public prompts, web requests, traces, shared memory, feedback and exports. Allow only a separately requested fixed public topic without company content. An unavailable optional tool cannot invalidate verified local facts.

## FinChat scope after the cash handoff

Keep the existing Program of Thought and typed compiler. Freeze feature expansion, including tuning, deep reports and Multi-LoRA. Address incorrect numerical acceptance before enabling general calculation claims in a release.

1. **Financial meaning.** Bind each percentage to a source span, basis, payer or recipient, direction, timing and requested output. Preserve explicit source evidence independently of the generated formula. Test equivalent expressions, opposite signs and fee-only answers using the same amounts. When the relationship is ambiguous, ask one targeted question. Never repair an economic disagreement by guessing.
2. **Goal coverage.** Use deterministic shortcuts only for unambiguous requests. For ambiguous business stories, keep separate goal IDs, required evidence and prerequisites. A missing quote blocks its conversion, not an independent local subtotal. Preserve one proposal for straightforward arithmetic. Parallelize independent work only. Key results by goal ID, bound timeouts and model calls, and assert one final response and one state update even after a retry.
3. **Rendering and memory.** Render numeric references from validated results with sign, unit, time and assumptions intact. Remove unsupported claims and mark missing goals. Store corrections with dependencies, invalidate stale results and keep hypothetical facts isolated. No new data collection for training.
4. **Evaluation.** Retain the [existing P0–P8 results](tests/decisions/README.md) as exposed regressions. Freeze code and oracles before drawing fresh problems. Have another teammate author unseen business structures in Arabic and English. Vary order, sign, period, role, distractors and missing information. Report complete answers, wrong answers, refusals, partial answers, paired consistency, model calls and p95 separately. Any unsupported financial result or private-data escape blocks the affected feature. If the gate fails, ship cash independently with that feature disabled.

## Release evidence and UGRF

For QA-01 record the tested revision, owner, reviewer, evidence and decision on all 22 rows. Rehearse from a fresh checkout with a second teammate. Check fixture versus live labels, offline behavior, provider timeouts, keyboard and narrow layouts, cancellation and rerun. Measure p95 on at least 30 requests per enabled path with declared hardware, concurrency and warm-up. Review the existing 2 s cash and 20 s enabled-RAG targets. No latency claim is established by this plan.

Use the [payroll experiment](../docs/payroll-stress-test.md) as a separate offline demonstration after its ledger reconciles to the baseline. Show a safe month-end and a shortfall on payday. Challenge the proposed collection with one piastre less, a later clearing date and a case where no single action works. Daily events are synthetic. Keep this experiment outside the four v1 routes and distinguish its daily assumptions from monthly cash stress.
