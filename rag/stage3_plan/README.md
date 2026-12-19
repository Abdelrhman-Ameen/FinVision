# FinChat Stage 3 · Qwen fine-tuning plan

[Issue #41](https://github.com/Abdelrhman-Ameen/FinVision/issues/41) · FinChat only · Decision record dated 18 December 2026

**Prepare the dataset now. Hold training and deployment.** The first experiment measures whether a small adapter improves the way Qwen assigns financial meaning to input numbers, chooses a tool and handles insufficient information. The deployed model and all customer data stay untouched. The experiment may legitimately end with the untuned system winning.

| Read this | To decide |
| --- | --- |
| [Qwen diagnostics, 72 single-turn cases and 8 dialogues](diagnostics.md) | Which failures come from planning and which survive a reference plan? |
| [Data sources and measured overlap](sources.md) · [80-repository register](inventory.md) | Which materials are useful, duplicative, restricted or out of scope? |
| [Customer data policy](customer-data.md) | What may a report influence and how is consent withdrawn? |
| [Experiment recipe and compute](training.md) | Which checkpoint, training parameters, resource checks and costs apply? |
| [Evaluation and release](evaluation.md) | How will a candidate earn deployment or be rejected? |

## 0 · Decide what to fix first

With **no training**, the current service matched 32 of 48 solvable calculations in paired-order probes. Revising the format and instructions brought one candidate to 41, with no wrong receipts on those 48. A later combination reached 43 with one wrong verified receipt. The current service and the 41-match ID variant both issued eight unsupported verified calculations on 24 ambiguous inputs. Three remained after substituting reference plans. Those included a count used as a price and prices with incompatible bases. These development probes cannot estimate production accuracy.

**First fix the handoff between conversation state and calculation.** Across eight four-turn conversations, 8/8 opening requests returned the expected result. Only 2/24 follow-up changes returned the expected calculation. The same updated facts supplied as standalone requests matched 24/24. Three incorrect follow-up receipts were marked verified. The planner received extra numeric candidates on 15 edits, lacked a required value on two and received exactly both active values on seven. [See the dialogue controls and state contract](diagnostics.md#correction-dialogues-as-a-separate-diagnostic). This comparison isolates a practical bottleneck while leaving the relative contributions of wording, history and routing unresolved.

**Investment order** — fix state handoff, validation and the planning contract, rerun untuned Qwen, then spend on training only if the remaining errors justify it. This follows [#41](https://github.com/Abdelrhman-Ameen/FinVision/issues/41) and its dependency on Stages 1 and 2. No public release is implied by a successful training run.

### Architecture and ownership of decisions

| Step | Responsibility | Train in the first pilot? |
| --- | --- | --- |
| LangGraph ingress, privacy and company routing | Reject unsafe paths, isolate tenant evidence, resolve a permitted session and restrict available tools. | No |
| Parser and state | Normalize numbers, currencies, scale, time, unit and evidence span. Mark corrected, superseded or hypothetical facts. Preserve source turn and ID. | No |
| `ToolPlan` | Choose intent, operation, issue, facet, deliverable and one role per amount. Treat each mention independently. | **Only candidate** |
| Pre-execution validation and Python | Enforce the tool allowlist, evidence support, compatible dimensions, period, currency, denominator and signs. Execute with Decimal or ask a targeted clarification. | No |
| RAG, official data and synthesis | Resolve historical and current claims against permitted, dated sources. Keep verified calculations and retrieved evidence separate. | No |
| `ContextDecision`, `LotLinks` and table review | Independently measure turn selection, inventory links and period/metric scope. | Later only on evidence of residual errors |
| Response, verification and audit | Check claims, rendered values, units, citations and privacy. Keep the unmodified verifier separate. | No |

### Prerequisites for training

- [ ] **Gate A · Scope.** Document Stage 1 and Stage 2 sign-off, including tools, session corrections, retrieval snapshot, freshness and security boundaries. Run [the minimum checks](../README.md#minimum-checks-before-stage-3) and the full exposed regression suite. Fix test failures in their owning components. Never relabel failures as training wins.
- [ ] **Gate B1 · State.** Add a typed active-fact snapshot, aligned to source IDs and a specific business scenario. Route corrections through one update path. Preserve unchanged fields, exclude superseded values, separate hypothetical inputs and invalidate dependent calculations. Check all eight exposed dialogues and 24 fresh-session controls. Require equal results for each unambiguous edit, zero stale verified receipts, no unrelated carry-over and successful deletion. Sign off on new unseen development families as well.
- [ ] **Gate B2 · Validation.** Carry a typed amount record with source span, turn, ID, unit, quantity basis, currency, scale, cadence, explicit period, semantic role and confidence in the underlying evidence. The model may reference an ID but cannot invent a value or conversion. Ensure the final check runs on every execution and fallback path. A count cannot be a price, capital cannot stand in for sales, a batch is not a month and a bag price cannot be divided by a kilogram price without a conversion. Validate old/new order from meaningful evidence. Allow negative results. Never infer history from magnitude.
- [ ] **Gate C · Ambiguity.** Prevent label heuristics from silently clearing a genuine ambiguity. Resolve a conflict only through new validated evidence or user clarification. Check missing arguments, duplicate IDs, zero denominator, discounts with unknown basis, unit-price and total confusion, currency, incompatible rates, already-deducted costs and unknown time horizons. No verified receipt on the 24 exposed negative controls. Reference plans must pass the 48 positives. Include positive neighbors so excessive abstention fails too.
- [ ] **Gate D · Contract.** Compare the list and numeric-ID dictionary variants on a fresh development cohort, using identical validators. Choose the safest eligible untuned variant, then freeze exactly one schema, role dictionary, serialization and prompt before generating labels. Pin config, graph revision, base digest, tokenizer, index, test protocol and run environment. Measure both the raw planner and complete graph. Confirm `ToolPlan` is actually invoked on the intended cases.
- [ ] **Gate E · Need.** On 160 development requests, require at least 12 reproducible planner-attributable failures across three or more independent scenario families, with at least one Egyptian family. Confirm that substituting the reviewed plan fixes those outcomes. Classify missing inputs as parser or state defects. Route correct-plan failures to the validator or executor. Admit only errors where the current fields suffice and the model misreads intent or role. Otherwise retain the baseline, gather independent evidence or redirect work to the failing component. This is a proposed investment threshold.
- [ ] **Gate F · Data.** Lock the independent test and safety manifests before training. Ensure no exposure to label writers, trainers or prompt authors. Require privacy, source, split, arithmetic and label review, an executable mask test, a cost estimate and an approved compute route. No weights change before all gates pass.

## 1 · Build the first dataset

**One final training row equals one invocation of the candidate planner.** Raw scenarios can contain multiple turns. A row may contain prior fictional turns if the current invocation receives them. An entire dialogue and its variants belong to one partition. The allocation is a collection target. Data authoring remains pending.

| Primary task | Egyptian Arabic | MSA | Arabic + English terms | English | Train total |
| --- | ---: | ---: | ---: | ---: | ---: |
| Valid plans, role binding and reordered operands | 192 | 48 | 48 | 32 | 320 |
| Missing, conflicting or incompatible inputs | 120 | 30 | 30 | 20 | 200 |
| Corrections, references, supersession and hypothetical choices | 72 | 18 | 18 | 12 | 120 |
| Calculation plus a public method, fact or decision | 60 | 15 | 15 | 10 | 100 |
| Numeric background or research without a calculation | 36 | 9 | 9 | 6 | 60 |
| **Total** | **480** | **120** | **120** | **80** | **800** |

All candidate scenarios can be model-generated and supplied by the project owner. See the [Stage 3A intake format](sources.md#stage-3a-intake). Keep each family small, at most four accepted rows. Build a reserve queue to replace rejects. Train only on states the deployed graph can present to this schema. If a routing shortcut always handles a pattern, keep it as an end-to-end test and replace its training slot with an eligible row from the same bucket. No overlap with the [72 development probes](diagnostics.md), existing feedback registry, reliability fixtures or benchmark prompts. Aim for 1,000–1,200 candidate train rows to obtain 800 accepted rows. Author development, blind and safety data separately.

### What writers should vary

- Cover all 18 operations in [the live registry](../planner.py#L18). Include at least eight valid examples per operation within the 320 valid cases, including both languages and both orders when order is meaningful. Use longer examples for landed cost, break-even and operating result. Maintain operation counts and record how often each reaches the model.
- Across the 320, include at least 100 pairs where the answer remains constant while role order changes. Include examples where the same numbers produce different correct plans after the role words change. Do not reward shortcuts based on the first number, largest number or business name.
- Use unfamiliar settings such as laundry services, repairs, printing, small manufacturing, transport, tutoring and subscriptions. Vary cost per item, expense per period, service charge, inventory basis and seasonal timing. Hold out entire sectors, styles and generation batches for transfer.
- Include colloquial compounds, regional spellings, Arabic and Western digits, decimals and separators, percentages, currency symbols, amounts in words, zero, declines and losses. Verify all parsed spans before fitting a label. If parsing is wrong, send it to the parser queue. Never teach the model to salvage a truncated amount.
- Make missing information explicit in the label. Ask for the minimum missing fact instead of guessing. Distinguish incomplete data from incompatible data, a complete question from a request for advice and a hypothetical edit from a real correction. Include realistic corrections after two to four turns when the runtime passes that history.
- For mixed questions label the calculation and independent evidence goal. A single `ToolPlan` currently has one operation and one deliverable. Multiple independent calculations, unsupported concepts or a need for two tools require graph decomposition, targeted clarification or a new versioned contract. Do not force them into the nearest operation.
- Every training family must use independently invented amounts and text. Do not use a model response as the reference answer. Treat generated text and suggested labels as untrusted candidates. Record the batch, permitted use and review decisions. Reconstruct reference results independently from user turns.

### Concrete annotation example

A fictional writer submits “الشهر ده الإيراد ٩٦٠٠ جنيه، والشهر اللي فات كان ١٢٠٠٠ جنيه. نسبة التغير كام؟”. The first ID is **new**. The second is **old**. The current list contract's target is shown below. This example is documentation and ineligible for the evaluation sets.

```json
{"intent":"calculate","facet":"general","operation":"growth","issue":"none","operands":["new","old"],"deliverable":"none"}
```

The independent oracle checks (9,600 − 12,000) / 12,000 × 100 = −20%. The numeric result belongs to a separate review record. Reverse the clauses and the roles must reverse while the result stays constant. With the experimental dictionary contract, use `{"1":"new","2":"old"}` instead of the list. Train on one selected contract only. If the previous period is missing, withhold execution and ask for it. Current issue choices are `none`, `currency`, `period`, `net` and `ambiguity`. Represent missing roles under the actual schema and keep richer reason codes in the audit record. If the correct refusal is unrepresentable, change and revalidate the contract before training.

## 2 · Convert examples into immutable splits

1. **Write a scenario ledger first.** Assign opaque case, family, dialogue, source-lineage and author IDs. Record locale, dialect, sector, explicit facts, basis, turn references, valid alternatives, scope, expected deliverables and either a checked calculation or a blocking reason. Track provenance and authorization for each family.
2. **Partition before generating variations.** Assign the parent family to train, development or sealed evaluation. Keep translations, variants, original reports, company/year groups, linked sources, template ancestry and related requests together. Keep hidden sectors and new dialogue structures separate. Do not split randomly by row.
3. **Render the live input.** Use [`collect_amounts`, `planning_prompt` and `tool_contract`](../planner.py). The current turn comes first, followed by older turns in reverse chronological order. Never feed answer text, expected values, privileged state, source IDs absent from the runtime or evaluator comments. Derive the schema from each row's actual ID count.
4. **Create two independent checks.** A finance reviewer calculates or specifies the expected refusal without seeing the model output. A second reviewer checks Egyptian phrasing, roles, intent and sufficient evidence. Validate the dynamic JSON schema, ID coverage and role legality. Replay through the real graph and compare against the independent oracle. Escalate disagreements to a third reviewer. No unresolved case enters training.
5. **Quarantine overlap.** Hash raw and normalized text, delexicalized templates and semantic structures. Use character 5-gram similarity and multilingual embeddings to queue near-matches for review. Initial review triggers are Jaccard ≥0.80 or cosine ≥0.90. Calibrate on labeled duplicate and nonduplicate pairs. Preserve polarity, punctuation, negatives and units. Hold uncertain matches and split entire connected families together. The evaluation custodian returns collisions without exposing hidden prompts.
6. **Publish a manifest to the restricted experiment store.** Keep approved message-only JSONL separate from row metadata, oracle values, reviewer marks, consent records and evaluation labels. Record file hashes, schema, input renderer, checkpoint, tokenizer, code and source revisions, split counts, rights, review versions and exclusion reasons. Require a repeat build with identical hashes.

### Row handoff for the first data sprint

Use a restricted review ledger with one line per candidate. A proposed minimum record is below. The identifiers illustrate the format. Replace them with actual recorded values during implementation. The text, oracle and approved assistant message live separately. The trainer may consume only the materialized messages after the release checks pass.

| Ledger field | Example value or check |
| --- | --- |
| Identity and parentage | `case_id`, `family_id`, `dialogue_id`, `source_revision`, `variant_parent`, `split` |
| Provenance | Owner-supplied fictional case, batch ID, authorization record, creation and review dates, contributor codes, permitted use |
| Language and coverage | Egyptian, growth, reversed mentions, declining sales, one turn, no external facts |
| Facts and scope | ID 1 current month EGP 9,600, ID 2 previous month EGP 12,000, same business and measurement basis |
| Expected action | Calculate growth using ID 2 as old and ID 1 as new. No external lookup. |
| Independent check | Signed change −20%, both inputs traceable. Reverse order must preserve the result. |
| Approval and integrity | Two independent verdicts, conflict resolution if needed, input/label hashes, schema revision, renderer revision, status, expiry and revocation state |

For **day one**, use 40 original calibration cases with 16 valid, 10 insufficient, 6 corrections, 5 mixed and 3 background requests. Target 24 Egyptian, 6 MSA, 6 code-switched and 4 English. Run the frozen parser first, capture the actual payload, compare the two independent labels and replay the approved plan. Record four separate outcomes for input availability, model choice, validated execution and displayed answer. Keep failed cases in a component-specific development queue. Count accepted examples toward the 400 original rows only after the rubric stabilizes and a clean re-review. Never use the calibration batch as independent evaluation.

### Dataset acceptance checklist

- [ ] Counts reconcile by split, task, dialect, operation, family and source. Every accepted row is reviewable and reproducible. No invalid schema, duplicate, missing lineage or unauthorized material survives.
- [ ] Two-person review of every accepted row. Calibrate on the first 40 examples. Target at least 90% first-pass agreement on operation, per-ID roles and action. Resolve all conflicts and re-review affected families after rubric changes.
- [ ] Every supported calculation and blocking case passes independent validation and replay. Confirm no hidden answer tokens or private information. Restrict the trainer to approved columns and a read-only manifest.
- [ ] Verify the longest history, token boundaries and completion mask. Zero truncation of target JSON or source spans. No blind set in optimization, threshold tuning, retrieval examples or model selection.

## 3 · Run the experiment, then decide

Follow the [training recipe](training.md) and [evaluation protocol](evaluation.md). Test one planner-only adapter. Retain the best safe untuned path as the comparator. Keep [feedback](customer-data.md) disconnected. A separate future evaluation can address dialogue reconstruction or evidence use. A fine-tuned model cannot repair absent session writes, stale official data, search capacity, missing tenant authentication or a broken verification step.

### Proposed work split and calendar

This is a proposed split across three collaborators. Existing GitHub assignments stay unchanged. Timing assumes part-time work, available reviewers and an approved GPU. Advance by the checks above even if the dates slip.

| Window | ML / RAG owner | Application engineer | Evaluation and finance lead | Exit |
| --- | --- | --- | --- | --- |
| Days 1–3 | Isolate planner calls, classify failures, compare contracts | Build active-fact updates, enforce typed units, preserve uncertainty and test every fallback | Draft rubric, reserve families, build independent oracle and access policy | Exposed regression report and residual-error decision |
| Days 4–7 | Freeze schema, map reviewed scenarios to labels | Build serializer, provenance checks, privacy tests and isolated replay | Seal independent scenario families with a separate reviewer and review 40 calibration rows | Signed contract, split and quality targets |
| Days 8–14 | Review examples and train-only data pipeline | Test masking, deterministic builds, digests and rollback | Double-review labels, adjudicate and audit overlap | Approved 800 + 160 development, 320 blind and 160 safety requests |
| Days 15–17 | Run smoke, supervised pilot and development selection | Export matched artifacts and benchmark the serving path | Freeze scoring and verify no test access | One locked candidate or stop |
| Days 18–21 | Analyze aggregate deltas and write model card | Verify isolation, fallback, latency and recovery | Run one sealed comparison and sign decision | Adopt in restricted shadow, reject or collect a new independent set |

Budget reviewer time separately. The 1,440 planned items alone need about 96–144 reviewer-hours at two reviews of two to three minutes each. Authoring, rejects, oracle implementation, security and complex cases add time. Use independent, authorized reviewers for blind inputs. If only the three teammates are available, the evaluation lead and a non-tuning reviewer must keep sealed cases out of training and implementation decisions. Document any lack of independence and defer a production claim.

### Artifacts to produce during implementation

Keep only code, policies, sample-free manifests, synthetic public fixtures and an approved aggregate report in Git. Restricted storage holds the source and family ledger, review history, sealed benchmark, materialized datasets, exact environment lock, run configurations, loss and performance logs, model artifacts, incident/deletion map and rollback evidence. The final decision record must name a release owner, scope, comparator and candidate hashes, observed results, unresolved risks, costs, acceptance or rejection reason and recovery procedure.
