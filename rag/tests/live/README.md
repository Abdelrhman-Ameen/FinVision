# Live RAG scenarios

Start the local server with its prepared public index and Ollama model. Run the two commands from this directory, with a fresh output filename for each run.

    python run.py /path/to/results/baseline.jsonl --port 8011
    python run.py /path/to/results/verified.jsonl --port 8011

Each non-heading line in scenarios.txt is one distinct question. Text after the double pipe supplies the previous question in a follow-up. The matching line of criteria.txt defines the expected user outcome. Each JSONL row captures the original input, HTTP result, elapsed time, response blocks, limitations, citations and source excerpts. An existing log is never overwritten.

    python audit.py /path/to/results /path/to/active/evidence.sqlite

The audit compares the same 100 questions in order. It checks basic language consistency, source links, simple inline citation markers and exact WDI observation IDs and values for 13 cases. Use the database snapshot from the run. The checks use the stored snapshot as the reference. Open-ended usefulness, foreign-to-local extrapolation, unit interpretation and whether a study measures the requested outcome still require reading the response and its sources.
