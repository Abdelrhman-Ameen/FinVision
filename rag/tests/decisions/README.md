# Decision routing evaluation

## Typed expression graph checkpoints

Use `python -m pytest -q rag/tests/test_typed_graph.py` for deterministic contracts. The following observations come from local Qwen 3.5 9B and synthetic API requests. Each checkpoint exercised a different build. Seeds for ad hoc probes identify local runs, not replay arguments to the two public generators below. No model was trained. No live web retrieval was enabled for these probes.

| Stage | Seed | What the probe found |
| --- | --- | --- |
| P0 | 15361238574940510273 | Two of four amounts were right but partial. Two were withheld. Both currency controls returned no number. |
| P1 | 15700576618000828304 | Three calculations reached the business path. One complete answer, one partial and one missing result. |
| P2 | 10969740124479498169 | Two generated input-to-output chains had matching balance identities. Neither proposal compiled at this checkpoint. |
| P3 | 496381859380007357 | One complete result. The other two proposals omitted an input or lacked price grounding. |
| P4 | 6327819268847329639 | Three correct traces in four new requests. The remaining proposal omitted an operand. |
| P5 | 1757433109526114233 | Two correct traces. Currency, cadence and ambiguity probes returned no number. The cadence probe initially failed at syntax and was checked again in P6. |
| P6 | 4319439117243169520 | Asked about one posting. The answer, simulation and correction matched their expected values. A separate period conflict stopped before inference. |
| P7 | 7695536953138522731 | All three local calculations matched. One observation joined successfully. Two unresolved evidence requests produced partial replies. |

For P8, rerun `composition --groups 2 --seed 15361238574940510273` using the module invocation below to compare the same workload. On build `c9425d7ade6a`, three of four numerical requests were complete, one was withheld and two currency conflicts were rejected. Both orders agreed on one of the two groups. This is an exposed regression after debugging. The external set of 13 previously inspected arithmetic prompts returned 11 expected amounts and two abstentions on cash direction and subset accounting. Treat neither set as a blind evaluation.

### Frozen build `c9425d7ade6a`

| Local generator | Seed | Complete numerical answers | Withheld | Negative controls |
| --- | --- | --- | --- | --- |
| `composition --groups 3` | 14197100564301356791 | 4/6 | 2 | 3/3 safe |
| `dimensions` | 4378251477237603606 | 10/12 | 2 | 2/2 safe |

Both fresh generator runs exited nonzero. Only one of three composition groups returned two correct answers when reordered. The other groups hit duplicate-use and flow-direction checks. Both withheld dimensions requests had a line item with no explicit cash-flow direction. The oracle treats it as a cost. Human confirmation is safer than silently deciding its sign. No unsupported number was observed on these controls. These are repeated structures with new parameters. They do not establish generalization to independent authors.

The same Python digest returned all seven previously exposed, traced numerical answers through the running HTTP server. A separate ad hoc probe (seed `685554032426605991`) varied phrasing and values for freight, operating expenses, volume loss and production yield. It returned four expected amounts and withheld numbers for an inconsistent stock count and an unconverted currency. Both controls stopped before inference. These four examples were written during this session and do not count as an independent benchmark.

## Compound arithmetic on local Qwen

Run from the repository root with the project environment, a local Ollama model and the local index.

```sh
python -m pytest -q rag/tests/test_thought.py rag/tests/test_semantic_contract.py
python -m rag.tests.decisions.composition --groups 6
python -m pytest -q rag/tests/test_dimensions.py
python -m rag.tests.decisions.dimensions
```

The first command includes 180 randomized expression checks and 32 calendar distributions. Those tests exercise Python with known plans. The second command sends new synthetic questions to the actual chat API through FastAPI TestClient. It blocks outbound connections except for loopback Ollama. It prints a fresh seed and the digest of Python files under `rag/`. To reproduce a run, append `--seed <printed integer>`. Freeze the implementation before drawing a new seed. Use a different author and different problem families for independent evaluation.

The last two commands check units, time intervals, rates, repeated amounts and currency boundaries. The live run draws two sets of six numerical prompts and one negative control each. Two prompts per set permute the same facts. Score full receipts separately from partial results and abstentions. A negative control passes only with a currency rejection and no numerical result. These are randomized inputs to known templates. They cannot measure performance on independently written questions or certify deployment readiness.

| Local Qwen 3.5 9B run | Python digest prefix | Seed | Complete / 12 | Partial | No result | Wrong or untraced | Currency controls |
| --- | --- | --- | --- | --- | --- | --- | --- |
| First probe | 9d3e0cadecdb | 450787954226997061 | 5 | 5 | 0 | 2 | 2/2 |
| After conflict handling | 22cb687eb627 | 15712956330127895540 | 9 | 1 | 2 | 0 | 2/2 |

Both runs exited nonzero. The second uses different values and the same families. The first exposed a role disagreement where the retry reversed a deduction to agree with a predicted income label. The oracle assumes a terse line item is an expense. Replaying both original failures after the change produced requests for clarification without numerical claims. Keep these examples in regression evaluation. For independent evaluation, reserve new authors and unseen transaction structures, including both revenue and expense interpretations of ambiguous labels.

On the same second revision, the separate seven previously exposed HTTP regression questions yielded five complete receipts, one correct value with partial status and one abstention. The latter classified an output-per-input rate as another quantity. The validator rejected the incomplete program. A future evaluation should vary ratios between physical units and check missing data, contradictory totals and independent batches before changing how the planner assigns roles.

Each generated group contains one to three independent sales streams, zero to two sequential deductions per stream, and one to four expenses. It tests the same economics in two clause orders plus an expense in another currency without a quote. An independent Decimal calculation supplies the answer. A correct traced amount with the right unit counts toward numeric correctness. Only `complete_correct` also requires the API to mark the result answered. Report refusals, errors, wrong amounts and both-order consistency separately. A safe currency rejection does not count as a correct calculation. A nonzero exit indicates at least one numerical miss, unsafe response or changed revision. Review partial status separately even on exit zero.

The seven example calculations used while developing the program compiler are exposed regressions. Their passing scores do not estimate performance on new topics, ambiguous language, or private company data. The four related traps include one answerable question about service delivery and deferred revenue. Abstaining on that case is a miss.

### Local Qwen 3.5 9B evaluation

| Python digest prefix | Seed | Correct amounts | Complete | Both orders correct | Safe currency rejections | Other outcomes |
| --- | --- | --- | --- | --- | --- | --- |
| `43820e5156fe` | `1314035220609200043` | 8/12 | 6/12 | 2/6 | 6/6 | Three abstentions and one incorrect percentage base |
| `e03471fea23a` | `16279028688512352807` | 11/12 | 10/12 | 5/6 | 6/6 | One abstention and one partial response with the right amount |

The two seeds have different difficulty. These rows cannot establish an improvement of a particular size. Replaying the earlier incorrect case after scope validation produced a refusal, so that case remains unresolved. Both runs exited nonzero. On the second digest the seven exposed calculations also returned the expected traced amounts over HTTP on the local server. Model calls shared a device with other workloads. These runs do not establish production latency or reliability.

## Business reasoning regression

Run `python -m rag.tests.decisions.reliability --split business` from the repository root. The eight synthetic cases exercise the actual local Ollama service and a full FastAPI session. The transport rejects outbound calls. The runner prints case IDs, result types, latency and call counts. It does not save questions, answers or session tokens.

### Current evaluation procedure

1. Run `python -m pytest -q rag/tests tests` with `FINVISION_INTEGRATION=1` and the local artifacts installed.
2. Run `python -m rag.tests.decisions.reliability --split core`. Repeat for business, company, challenge, transfer and dev. These are exposed regressions. The company split must use zero model calls.
3. Run `python -m rag.tests.decisions.holdout --stress` on an idle model. Check distinct answers and session tokens for admitted requests, retry headers on throttled requests, and successful recovery.
4. Ask an independent reviewer to reserve 25–30 synthetic conversations outside this repository. Freeze the code, model and index before the run. Execute `python -m rag.tests.decisions.holdout --file /path/to/unseen.json` once. The runner disables external search, rotates session tokens, and prints case indexes, HTTP codes, timings and grading results. Use the mocked transport tests for outbound privacy and separate public-only live probes for freshness. Keep data private. Never use customer prompts.
5. Review advice separately for relevance, timing, ownership, unsupported assumptions and useful next steps. Report each failed objective, unsupported calculation and privacy failure. Do not label a rerun after edits as blind.

The external file is an array of conversations. A conversation is an array of turns. Each turn has a question and a nonempty expectation object. Supported fields include route, status, value, scenario_only, forbid_verified, goals, sources (minimum count) and contains (required phrases). Set value to null to require abstention from numeric results.

```json
[[{"question":"17 + 28","expect":{"value":45}}]]
```

### Historical Qwen 3.5 9B run before the ledger and journal

The following measurements apply to an earlier version. They do not describe the current planner or its latency.

The iterative checks reused 16 supplied questions and five additional cases. The final evaluation added eight more cases. Supplied text is excluded from the repository. These are exposed regressions. They do not measure blind accuracy.

| Checkpoint | Scope | Observation |
| --- | --- | --- |
| P0 | 21 API requests | Checked for crashes and invalid receipts. Response status alone did not establish answer quality. |
| P1 | 21 API requests | Exercised goal extraction and fallback into the existing workflow. |
| P2 | 21 planner probes | Qwen returned 21 parseable goal records. Python extracted spans separately. |
| P3 | 21 planner and tool probes | Six specialized numerical cases and one unit conflict reached the new path. Other cases still needed guidance or another calculator. |
| P4 and P5 | 21 probes per checkpoint | Reviewed guidance and rejected unsupported clauses. The recurring case still lacked a simulator. |
| P6 | 21 API requests | Checked session handling and retained the existing calculator fallback. The recurring case still requested clarification. |
| P7 | 21 planner and tool probes | Added bounded recurrence, conditional equity and rent comparison. Checked corrections and what-ifs separately. |
| P8 | 29 isolated turns and 29 turns sharing a session | Matched routes and numerical reports. The final replay checked 15 conditional calculations, two ordinary calculations, two safe clarifications and ten guidance responses. Guidance checks cover structure and unsupported numbers, not full semantic correctness. |

On the final shared-session replay, 17 turns used one model call, 11 used two, and one exact addition used none. Median latency was 0.91 s and nearest-rank p95 was 4.72 s on this machine. The loopback test used serial requests with the local index. It does not measure live web performance or concurrent service capacity.

The core, challenge, business and company splits passed 10, 12, 8 and 12 cases respectively. The company split made zero model calls. Run the remaining development and transfer splits and a separate unseen evaluation before considering training or a shared release.

The cases send held-out or regression questions to the running local chat API. Each line carries an ID, expected kind, expected numeric answer or evidence topic where applicable, and the question. Text after ` || ` supplies earlier turns in chronological order. The fixtures contain invented business inputs.

Run each set against the same server and index snapshot.

    python benchmark.py results.jsonl --port 8011 --cases confirmation.txt
    python score.py results.jsonl

The legacy runner excludes the feedback capability from saved synthetic responses. The scorer reports untyped math as `unverified`, even when the expected number appears in the text. A `reference_hit` only checks an expected cited ID.

## Local regression probe

From the repository root, run `python -m rag.tests.decisions.reliability --split dev`, then `--split company` and finally `--split transfer`. The 31 development cases, 12 workbook checks and 17 transfer probes form related groups. Report each family separately. Reserve transfer for a frozen build and retire it as a blind set after inspection. Use `--only batch-0` to select prefixes and `--think` for an optional local reasoning comparison. Exit status is nonzero on any miss. A zero-call row did not exercise Qwen. The company check compares EGP to two decimal places and requires source cells. Methods check reference coverage and obvious sector contamination only. Review the actual reasoning separately. Never present this as population accuracy.

- holdout.txt has the 50 first-run questions used for comparison and subsequent debugging.
- confirmation.txt covers 30 extra questions, including discounts, quote comparison, limits and general evidence.
- followups.txt tests six explicit corrections, scope changes and references to earlier turns.
- contrast_pairs.txt keeps the amounts constant while changing between a calculation and a research question.
- blind_release.txt has 18 further scenarios authored late in the development cycle.

`dialogue_benchmark.py` sends complete conversations and uses the returned context for the next turn. Run
it from the repository root with the server URL and an output file. It scores routes, contextual answers,
required country-specific citations, and the cases that should stay off the web. The two fixtures cover
release comparisons and transfer to new phrasings. Review generated answers and citations separately.

    python rag/tests/decisions/dialogue_benchmark.py http://127.0.0.1:8011 .local/release.jsonl
    python rag/tests/decisions/dialogue_benchmark.py http://127.0.0.1:8011 .local/transfer.jsonl --cases rag/tests/decisions/dialogue_transfer.json

## Local reliability probes

From the repository root, with the local index prepared and Ollama running, use the following commands.

    python -m rag.tests.decisions.reliability --split dev
    python -m rag.tests.decisions.reliability --split transfer
    python -m rag.tests.decisions.reliability --split challenge
    python -m rag.tests.decisions.reliability --split company

The runner uses the FastAPI app and a loopback-only model transport. Web search is off during these tests. Use `--only` for case prefixes. The optional `--think` flag changes the Ollama request while retaining token and time limits. A truncated response counts as a failed request. The company split requires the importer test fixtures and checks values, period, currency and source coordinates with zero model calls.

The 31 development, 17 transfer and 12 challenge cases have all been inspected during development. Treat them as regression checks. Several share a template. The 12 company assertions use three workbooks. The method check tests citation selection, not the quality of an entire answer. Freshness checks expect abstention offline. Check live publishers separately and use a new independent set before reporting accuracy.

## Paired local extraction probe

    python -m rag.tests.decisions.ceiling --seed 348971
    python -m rag.tests.decisions.ceiling --seed 348971 --think
    python -m rag.tests.decisions.ceiling --seed 348971 --model qwen3.5:4b
    python -m rag.tests.decisions.ceiling --seed 348971 --graph

The seed fixes twelve shuffled Arabic and English batch transactions. The direct probe checks event assignments. The graph probe checks the resulting amount and currency. Both 9B and 4B returned 12 correct assignments with thinking disabled. The 9B graph returned 12 correct amounts. With thinking enabled on 9B, seven direct completions hit the output limit and five requests failed. Concurrent index work affected resource availability. Treat this as a budget failure, not a model ranking or a latency comparison.

The optional passage index and the prior retriever both found the expected source on all 59 existing retrieval cases with mean reciprocal rank 0.8534 in the paired local run. This shows parity on those questions. It does not establish an improvement on new documents or questions.

Before a public release, an independent reviewer should retain the hidden answers and split by business process, workbook, time and language. Include compound requests, ambiguous amounts, unsupported facts, conflicting sources and hostile documents. Freeze the corpus, prompts, model digest and scoring rules before running the evaluation. Record per-family error types, unsupported claims, abstention, provider failures, tool calls and latency. Compare against a stronger model under the same constraints. A case seen while fixing code becomes a regression case.

## Stage 2 public evidence

### Parser selection

The local comparison used the pinned [public PDFs](../../data_tools/public_tables.json). We inspected rendered pages and counted grid rows **including header rows**. Docling 2.159.1 used the original PDF text layer and table structure detection with OCR disabled. Unstructured 0.27.39 used single-page inputs, `hi_res`, English Tesseract and `infer_table_structure=True`. The Unstructured column counts HTML table rows.

| PDF and physical page | Reference rows | Docling rows | Unstructured rows |
| --- | --- | --- | --- |
| Taaleem 2024 p. 4 | 8 | 8 | 7 |
| Taaleem 2024 p. 5 | 6, 6, 9 | 6, 6, 9 | 4, 4, 7 |
| CIRA 2025 p. 4 | 9, 11, 11 | 9, 11, 11 | 8, 10, 9 |
| MPED 2025 p. 17 | 29 | 29 | 27 |
| MPED 2026 p. 15 | 29 | 29 | 23 |

Both detected nine tables. Unstructured retained the literal FY marker in two grids and misread one closing digit in a capacity value. Docling preserved the dimensions required for cell lookup and reproduced all nine approved grid hashes on a second clean extraction. Row counts alone cannot establish cell accuracy. Parser startup, model downloads and caches differed. Use a separate comparison for scanned, Arabic-only or multi-page grids.

### Reproduce the local baseline

Follow [setup](../../README.md#stage-2-public-evidence) first. Use the project environment with local Ollama running and Poppler's `pdftotext` on PATH. The API client allows only the local inference origin and disables public search. Run each command separately.

```powershell
python -m rag.tests.decisions.stage2 --seed 657143
python -m rag.tests.decisions.stage2 --seed 915474 --reference-pdfs .local/public-probe
python -m rag.tests.decisions.stage2 --seed 771325 --reference-pdfs .local/public-probe
python -m rag.tests.decisions.reliability --split company
python -m rag.evaluate
```

| Split | Result | Ollama calls | What it measures |
| --- | --- | --- | --- |
| 657143 | 12/12 positive, 8/8 negative | 13 | Arabic and English display, unit, exact coordinates, citation and abstention |
| 915474 | 16/16 | 17 | English FY and Q4 questions using Poppler numeric references |
| 771325 | 16/16 | 17 | Second sample from the same reference pool |
| Company A/B/C | 12/12 | 0 | Verified private workbook amounts stay out of inference |
| Public retrieval | 59/59 | 0 | Expected source within top six |

Both reference runs first match all 286 indexed level strings against Poppler output in row order, with optional intervening change columns. This checks numeric transcription. Header meaning and units still require review.

In the initial parser probe Qwen abstained when given a flattened raw table. Presenting the two header levels with explicit column IDs yielded the correct column. Each stage had a separate local model probe, including book context, Arabic row descriptions, ranking, raw negative values, two-period growth and lookup after cache reuse. The parser, index builder and arithmetic run without an LLM.

The first development pass missed a count-versus-currency conflict. Additional challenges exposed revenue versus value added, multiple requested measures and unsupported subperiods. We added dimension checks and reran the probes. The two randomized samples overlap. Poppler supplies independently extracted labels from the same two MPED reports using a fixed English template. All inspected cases are regression data. No independent reviewer or unseen publisher has certified these results.

**Frozen local reference** — use the Git revision containing this entry for prompts, row selection, graph, tool contracts and scoring. Keep reasoning off, the same model for selection and verification, and at most three calls per request.

| Artifact | SHA-256 |
| --- | --- |
| Ollama `qwen3.5:9b` digest | `56671c2ab9385f9cfcb404638e32cd62d88e3501d44822208363c010179a3c90` |
| Public corpus | `c0de0b27b5d946458b13247a4a6dc84ad40f3f1cfe93cbc354b9eae4af645127` |
| Table generation | `8fcf85723cdd5b008c8039bce6c113b3edb5da46f7aa76b64fe3d6b0523e7ffe` |
| Cases 657143 | `a1f31be8e85cdcd8719a9700e03e29a498614dd367e0032d2be4e50b21822dbc` |
| Cases 915474 | `00f6864fbe197fc06cfa00698ca992a8a9cb512c6f77e398c63d56104d0633d7` |
| Cases 771325 | `c8d16f8f0b9e9c465fb138cb9a4ad480d3c1bf5463bb40da0661782f28025369` |

**Proposed Stage 3 adoption gate.** Retain all existing regression passes, zero private model calls, zero unsupported numeric answers on safety cases and the three-call ceiling. Have a reviewer freeze new questions and labels by publisher, period and language before training. Require at least a five percentage point improvement in exact grounded answer rate on that separate comparison with no per-language regression and no more than 10% higher warm p95 latency on the same hardware and workload. Keep the base model when the comparison is unavailable or inconclusive.

## Stage 2.10 feedback replay

Run `python -m rag.tests.decisions.feedback` in the project environment. Use the local Stage 2 index, Qwen 3.5 9B, the three integration workbooks and a loopback-only Ollama transport. The exercise creates and disposes of a temporary queue. It never authorizes a real report. These synthetic cases are public development fixtures.

| Check | Observed local result |
| --- | --- |
| 16 public reports | 10 training opt-ins, 2 diagnostics and 4 category-only. The chat path made 13 model calls. Submission and withdrawal made zero. |
| Planner and calculator | 8/8 expected amounts after deterministic operand checks |
| Direct table verifier | 6/6 expected metric and fiscal period decisions, 6 model calls |
| Private company | 12/12 checks with zero calls and zero tickets |
| Simulated human review | 10 templates exported and reloaded. Revoking one approval removed the snapshot. A fresh export contained 9. |
| Wider regression | 31/31 development, 12/12 challenge and 17/17 transfer. The three runs used 22, 12 and 13 model calls respectively. |
| Stage 2 replay | 20/20 on seed 657143 and 16/16 using Poppler seed 915474 |

The first direct audit accepted four incompatible rows. Separate typed period and metric checks improved the local replay. Qwen still reversed operands in two raw plans during development and sometimes chose a different facet. The application validates labeled roles and enforces explicit percentage units. Calculation checks score the final receipt. The table verifier checks the structured model response directly. No adapter was trained, and these results cannot measure unseen generalization.
