# Decision routing evaluation

The cases send held-out or regression questions to the running local chat API. Each line carries an ID, expected kind, expected numeric answer or evidence topic where applicable, and the question. Text after ` || ` supplies earlier turns in chronological order. The fixtures contain invented business inputs.

Run each set against the same server and index snapshot.

    python benchmark.py results.jsonl --port 8011 --cases confirmation.txt
    python score.py results.jsonl

The runner creates a fresh output file and records the complete response. The scorer checks the requested route. For calculations it checks the displayed result before the formula. For focused evidence it checks the expected topic and the presence of a source. These checks do not verify each claim or the practical quality of prose.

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
