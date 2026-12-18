# Decision routing evaluation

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
