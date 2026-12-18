# Decision routing evaluation

The cases send held-out or regression questions to the running local chat API. Each line carries an ID, expected kind, expected numeric answer or evidence topic where applicable, and the question. Text after ` || ` supplies earlier turns in chronological order. The fixtures contain invented business inputs.

Run each set against the same server and index snapshot.

    python benchmark.py results.jsonl --port 8011 --cases confirmation.txt
    python score.py results.jsonl

The legacy runner stores the full synthetic response. The scorer reports untyped math as `unverified`, even when the expected number appears in the text. A `reference_hit` only checks an expected cited ID.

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
