# دليل المؤسس

The localhost chatbot answers questions from the project's public knowledge base. Its FastAPI server retrieves evidence locally and can generate cited responses with Gemma via Ollama or with Gemini 3.5 Flash-Lite. Questions about supported annual indicators use exact dated observations from the local data snapshot.

## Run from the repository root

Use Python 3.12 on a machine with a recent x64 CPU. These PowerShell commands use uv to create an isolated environment.

```powershell
uv venv --python 3.12 .local/rag-venv
uv pip install --python .local/rag-venv/Scripts/python.exe -r rag/requirements-dev.txt
if (!(Test-Path '.local/rag.env')) { Copy-Item rag/rag.env.example .local/rag.env }
```

Select the generator in `.local/rag.env`. For Gemma, start Ollama with `OLLAMA_NO_CLOUD=1` and an installed `gemma3:4b` model. Set `RAG_PROVIDER=ollama`, `OLLAMA_MODEL=gemma3:4b`, and `OLLAMA_URL` to the Ollama loopback origin. For Gemini, set `RAG_PROVIDER=gemini` and fill in `GEMINI_API_KEY`. Environment variables take precedence over the file. Keep keys out of the shell command line and repository history.

```powershell
& '.local/rag-venv/Scripts/python.exe' -m rag prepare
& '.local/rag-venv/Scripts/python.exe' -m rag serve
```

Open [the local chat](http://127.0.0.1:8000/). Add `--port 8001` to the serve command if the default port is occupied. The first preparation downloads the pinned multilingual E5 tokenizer and ONNX model, about 129 MiB combined, and verifies both SHA-256 hashes. It builds SQLite and the NumPy vector index. Run `prepare` again after changing the knowledge base or its snapshots. Generated files and local configuration live under Git-ignored `.local/`.

## What happens to a question

The local semantic planner reads the question, recent turns and a numbered list of amounts found verbatim in the input. It selects calculation, research or both. Python validates the operand references and applies the calculation. A computed block uses the user's figures and has no external citation. A mixed answer keeps the computed result and attaches references to the research blocks. Missing, incompatible or ambiguous figures trigger a targeted follow-up.

Focused research covers small shops, food outlets and local services in Egypt. The retail cards in the knowledge base cover demand, location, pricing, inventory, cash, payments, channels, regulation, tax, staffing, customers, food operations and suppliers. Published Egyptian data offers local context. Cross-market operating methods come with their applicability limits. Wider questions still use the general index.

For local Ollama, set OLLAMA_PLANNER_MODEL to use a separate model for planning. With the tested qwen3.5:9b local configuration, the main model plans the answer. Set RAG_SEMANTIC_PLANNER=1 to try another local model explicitly. RAG_SEMANTIC_PLANNER=0 disables planning for comparison or troubleshooting. Gemini planning is opt-in with RAG_SEMANTIC_PLANNER=1.

Set `RAG_WEB_SEARCH=auto` in `.local/rag.env` to enable web lookup with local Ollama. Auto uses Ollama Web Search when `OLLAMA_API_KEY` is present and Exa's rate-limited hosted search otherwise. A clear public question can trigger one outbound query when local retrieval has no supported answer. Generation and citation review run locally. Web sources are marked in the sources panel. [Ollama Web Search](https://docs.ollama.com/capabilities/web-search) · [Exa hosted search](https://exa.ai/docs/get-started/exa-mcp)


1. The server handles standalone greetings, thanks, and other recognized conversational turns directly in Arabic or English. These replies skip retrieval and generation. A greeting with a business question continues to evidence lookup. Follow-ups can reuse the last substantive question.
2. It retrieves with SQLite FTS5 across the passage text and cosine similarity over the 384-dimensional source embeddings, using `intfloat/multilingual-e5-small` on the CPU. It combines the rankings and keeps one passage per publication, with a preference for matching country evidence. Book queries can search the page-level text directly.
3. The configured model receives a bounded set of evidence excerpts, the question and short question history, and returns structured text blocks with numbered sources. The server validates the structure and checks every citation against the evidence included in that request. It supplies the actual source links, dates and attribution.
4. For supported questions about a specific historical year, it looks up the annual observation and cites the original WDI series. For selected Egyptian figures, it can cite the dated Central Bank or Ministry of Planning release. It gives a coverage message and official reference for values outside the snapshots.

The local page keeps the current conversation in browser memory. In Gemma mode, generation requests go to the loopback Ollama server. In Gemini mode, questions and evidence excerpts go to Gemini, so use public or non-sensitive questions. The local index contains published evidence and annual data. [Embedding model card](https://huggingface.co/intfloat/multilingual-e5-small) · [Gemini structured output](https://aistudio.google.com/docs/structured-output)

## Tests

```powershell
& '.local/rag-venv/Scripts/python.exe' -m pytest rag/tests/test_rag_chat.py -q
& '.local/rag-venv/Scripts/python.exe' -m rag.evaluate
```

The API tests use a mocked Gemini response and verify source links, citation validation, missing evidence, historical and unavailable current figures, follow-up context, and quota and input errors. The evaluation builds on the 59 author-written corpus questions and exercises the actual local ONNX and SQLite retrieval path. These checks measure retrieval and citation wiring. Evaluate factual grounding on fresh questions when preparing a public release.

For a live smoke test, ask whether an Egyptian study compared loans and grants for small businesses and check that the answer opens the study in the sources panel. With web search enabled, run `rag/tests/decisions/benchmark.py` with `--cases rag/tests/decisions/web_search_holdout.txt` to compare local, web and clarification routes.

Public corpus rebuilds stage the SQLite evidence and vector files together before changing the active index pointer. A running server keeps its current public snapshot until restarted. Previous public index generations are retained for readers using those snapshots.

## Local API

| Route | Purpose |
| --- | --- |
| `GET /` | Chat interface |
| `GET /api/status` | Index size, configured provider and model, and generator readiness |
| `POST /api/chat` | JSON with `question`, optional `previous_questions` and optional ISO-3 `country` |

The server binds to loopback. A public deployment needs its own authentication, quota controls, live-source policies and review of how user data is handled.
