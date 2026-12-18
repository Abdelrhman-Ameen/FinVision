# FinChat

The localhost chatbot answers questions from the project's public knowledge base. Its FastAPI server retrieves evidence locally and can generate cited responses with Qwen via Ollama or with Gemini 3.5 Flash-Lite. Questions about supported annual indicators use exact dated observations from the local data snapshot.

## Run FinChat

See the [local setup and test commands](../HOW_TO_RUN.md). The [chat request state diagram](../docs/diagrams/rag-chat-request.md) shows the request lifecycle.

## Private company evidence

The separate [company evidence endpoint](../docs/company-profile.md#finchat-handoff) reads reviewed annual figures and selected numeric schedule entries locally. It does not send uploads to the chat generator or web search. In the chat page attach a reviewed `finvision.company.v1` JSON export, check the reporting period and ask for a line item. The selector defaults to the latest actual period when available. The response links the amount to workbook cells. Detach the file to return to public chat. A rejected file disables submission until replaced or detached. Switching modes clears the public session token. Raw spreadsheets must go through the importer first.

## FinChat architecture roadmap

These stages describe FinChat only. The repository-wide MVP milestones follow a separate schedule.

| Stage | Scope | Completion criteria |
| --- | --- | --- |
| 1 · Core workflow | LangGraph routing, a unified planner, typed session state and deterministic financial tools | Tool arguments, calculations, corrections and missing-input behavior pass the agreed scenarios. |
| 2 · Retrieval and evaluation | Passage-level search, reranking, source verification, private company isolation and an independent benchmark | Freeze the untuned Qwen baseline, tool contracts, corpus revision, test split and adoption thresholds. |
| 3 · [Qwen fine-tuning (AB-06, #41)](https://github.com/Abdelrhman-Ameen/FinVision/issues/41) | Planned research after Stages 1 and 2 are complete | Compare the adapter with the frozen baseline on unseen scenarios. Keep the baseline if the adapter misses the agreed quality, safety or latency targets. |

### Stage 3 experiment

Start with a supervised QLoRA pilot on reviewed Egyptian Arabic and English examples covering financial reasoning, dialogue corrections and structured tool calls. Then evaluate retrieval-augmented fine-tuning (RAFT) with relevant passages, distractors and missing evidence. Compare base and tuned Qwen with and without retrieval. Keep the graph and tool contracts fixed when comparing the two complete systems.

Training is offline. The adapter is optional at inference time. LangGraph still orchestrates tools, Python calculates amounts, and cited retrieval or official APIs supply historical findings and current figures. Private company data stays outside training and public search.

## How FinChat routes a question

FastAPI validates the request and handles simple greetings. A verified opening balance can be recalled from a session snapshot. Other public requests enter one compiled [LangGraph workflow](workflow.py). The optional semantic planner helps interpret a question. The graph runs even when `RAG_SEMANTIC_PLANNER=0`.

```mermaid
flowchart TD
    U[FinChat] -->|Reviewed company JSON| X[Local evidence endpoint]
    X --> Y[Amount and source cells]
    U -->|Public question| Q[Check short-lived session]
    Q --> R[Resolve context and missing inputs]
    R -->|Exact glossary request| A
    R -->|Two or three annual questions| P[Read each observation in parallel]
    R -->|Opening budget or setup cost| A[Return answer and sources]
    R -->|Public IMF GDP projection| I[Read WEO unit, edition and value]
    I -->|Verified| A
    I -->|Unavailable or incompatible| A
    R -->|Other questions| O[Check dated observations]
    P --> O
    O -->|Purchase and sale| B[Qwen labels event clauses]
    B --> T[Validate roles, units and stock fate]
    T -->|Missing or conflicting| A
    T -->|Verified| N[Compute lot result in Decimal]
    N --> A
    O -->|Other tasks| C[Calculate in Python]
    C -->|Research needed| D[Check direct evidence]
    D -->|No direct answer| L[Plan and retrieve locally]
    L -->|Evidence| G[Generate and check citations]
    G -->|Insufficient support| F[Try a local evidence card]
    D -->|Explicit web or missing data| W{Allow public search?}
    L -->|No hits| W
    G -->|Reviewed draft| W
    F -->|Still unsupported| W
    W -->|Yes| S[Search public sources]
    S --> V[Filter and verify web claims]
    V -->|One safe alternate at most| S
    V --> A
    W -->|No| A
    R -->|Clarification or currency answer| A
    O -->|Comparison or exact observation| A
    C -->|Calculation only| A
    D -->|Direct answer| A
    L -->|Book or evidence card| A
    F -->|Supported| A
```

<details>
<summary>Trace an example and inspect the actual graph</summary>

Try **Inflation in Morocco in 2021? Inflation in Egypt in 2020?** The resolver identifies two independent requests. LangGraph dispatches each with `Send`. Each worker reads the local snapshot through a separate read-only SQLite connection. The join orders results by clause, removes duplicate IDs and numbers the citations. It asks for a narrower comparison above four unique readings. A missing reading stays missing. The graph skips generation and public search for this comparison.

To inspect every edge locally, run this from the repository root in the project environment.

```shell
python -c "from rag.workflow import CHAT_GRAPH; print(CHAT_GRAPH.get_graph().draw_mermaid())"
python -m pytest -q rag/tests/test_workflow.py
```

</details>

<details>
<summary>State, privacy and failures</summary>

- [Typed state](chat_state.py) lasts for one request. The retriever, provider clients and settings travel through runtime context. FinChat uses no graph checkpointer and disables LangSmith tracing for each invocation. The browser starts with `session: ""` and sends the opaque token returned in `context_update.session` on subsequent turns. [Server snapshots](session.py) include up to three prior questions, the pending prompt and a typed opening expense when known. They expire after 30 minutes or earlier on eviction from the 512-entry process-local cache. Tokens are bearer capabilities. An expired token produces HTTP 409. Clients omitting the session field can still supply their own short history.
- [Web policy](web_workflow.py) checks the setting, evidence gap and public scope before search. An unsupported public brief may try one distinct, screened query. Both attempts apply source filters. A failed second attempt retains the original evidence for the publication fallback.
- [Answer assembly](chat_answers.py) combines computed blocks with cited evidence. An unsuccessful generation can still return a verified calculation. A provider error without a usable fallback retains its HTTP error code.
- The graph has a 45-second deadline and a shared limit of three model requests including retries. Four chat turns can run concurrently per process. Excess turns receive HTTP 429 with Retry-After. JSON and NDJSON clients use the same graph. Only search progress and the final result reach the browser. Cancelling the stream cancels the graph task.
- The private company evidence endpoint bypasses the chat graph. Public chat still uses the configured provider, so keep private figures out of public prompts.

</details>

## What happens to a question

When enabled, the semantic planner reads the question, recent turns and a numbered list of amounts found verbatim in the input. It selects calculation, research or both. Python validates the operand references and applies the calculation. A computed block uses the user's figures and has no external citation. A mixed answer keeps the computed result and attaches references to the research blocks. For a single [purchase and sale](transactions.py), Qwen links clause IDs to events. Python checks all amounts, distinguishes capital from fees and calculates with Decimal. The result includes the formula, inputs and currency. Unsold inventory with an uncertain fate, mixed currencies and unclear unit prices require clarification. Multiple lots, partial spoilage and inventory valuation need additional rules. Other legacy calculations may still return text only.

Focused research covers small shops, food outlets and local services in Egypt. The retail cards in the knowledge base cover demand, location, pricing, inventory, cash, payments, channels, regulation, tax, staffing, customers, food operations and suppliers. Published Egyptian data offers local context. Cross-market operating methods come with their applicability limits. Wider questions still use the general index.

For local Ollama, set OLLAMA_PLANNER_MODEL to use a separate model for planning. With the tested qwen3.5:9b local configuration, the main model plans the answer. Set RAG_SEMANTIC_PLANNER=1 to try another local model explicitly. RAG_SEMANTIC_PLANNER=0 disables planning for comparison or troubleshooting. Gemini planning is opt-in with RAG_SEMANTIC_PLANNER=1.

The Ollama example uses `RAG_WEB_SEARCH=auto`. Existing installations must set it in `.local/rag.env` and restart the server. The default without a setting is `off`. Auto uses Ollama Web Search when `OLLAMA_API_KEY` is present and Exa's rate-limited hosted search otherwise. A clear public question can trigger a web lookup when local retrieval has no supported answer. Generation and citation review run locally. Web sources are marked in the sources panel. [Ollama Web Search](https://docs.ollama.com/capabilities/web-search) · [Exa hosted search](https://exa.ai/docs/get-started/exa-mcp)


For a single named country, future year and explicit IMF GDP request, the graph can read [IMF DataMapper](https://www.imf.org/external/datamapper/) directly. It sends only fixed dataset paths and a country code. The graph checks the WEO edition, series, unit, country and year before presenting nominal GDP in billions of current US dollars (NGDPD), per capita GDP in current US dollars (NGDPDPC) or annual real GDP growth (NGDP_RPCH). Missing measures stay missing. For Egypt, current urban annual CPI and policy decisions require dated official evidence. Older releases cannot be promoted by general generation on those routes. Disabling web lookup also disables these calls.

Opening a shop with a stated budget starts a local cost checklist. The session tracks the pending question so a confirmation can advance to setup or stock costs. No local price estimate is inferred. Qwen can also select relevant operating methods from a bounded catalogue of reviewed cards. These display the existing text with its sources and limitations. Generated claims still go through citation checks.

1. The server handles standalone greetings, thanks, and other recognized conversational turns directly in Arabic or English. These replies skip retrieval and generation. A greeting with a business question continues to evidence lookup. Follow-ups can reuse the last substantive question.
2. It retrieves with SQLite FTS5 across the passage text and cosine similarity over the 384-dimensional source embeddings, using `intfloat/multilingual-e5-small` on the CPU. It combines the rankings and keeps one passage per publication, with a preference for matching country evidence. Book queries can search the page-level text directly.
3. The configured model receives a bounded set of evidence excerpts, the question and short question history, and returns structured text blocks with numbered sources. The server validates the structure and checks every citation against the evidence included in that request. It supplies the actual source links, dates and attribution.
4. For supported questions about a specific historical year, it looks up the annual observation and cites the original WDI series. For selected Egyptian figures, it can cite the dated Central Bank or Ministry of Planning release. It gives a coverage message and official reference for values outside the snapshots.

The local page holds displayed messages in memory and keeps the session token in tab storage when available. Reloading can recover follow-up context without restoring the transcript. In Ollama mode, generation requests go to the loopback server. In Gemini mode, questions and evidence excerpts go to Gemini, so use public or non-sensitive questions. The local index contains published evidence and annual data. [Embedding model card](https://huggingface.co/intfloat/multilingual-e5-small) · [Gemini structured output](https://aistudio.google.com/docs/structured-output)

## Scope and trade-offs

- The [glossary](concepts.py) handles fully matched definitions and comparisons. It uses the [SEC financial statements guide](https://www.sec.gov/about/reports-publications/beginners-guide-financial-statements) and existing reviewed operating methods. It does not evaluate a company's financial performance.
- The [retriever](retrieval.py) ranks up to eight eligible method cards using terms, embeddings and the requested operations. The selector returns IDs. A method reference by itself does not establish the user's price, profit or demand.
- Search transport accepts a bounded [public topic](web_search.py) built from vocabulary, countries and years or a fixed official lookup. This can omit an uncommon public term. Keep confidential questions out of public chat. The private endpoint validates evidence consistency but cannot authenticate an uploaded export.
- Some specialized paths and fixed historical snapshots remain. There is no multi-tenant identity, signed profile store, distributed memory, production load target or automatic approval for deployment.

## Tests

```powershell
& .\.venv\Scripts\python.exe -m pip install -r rag/requirements-dev.txt
& .\.venv\Scripts\python.exe -m pytest rag/tests -q
& .\.venv\Scripts\python.exe -m rag.evaluate
```

The API tests simulate Gemini, Ollama and web responses and verify source links, citation validation, missing evidence, historical and unavailable current figures, follow-up context, and quota and input errors. The evaluation builds on the 59 author-written corpus questions and exercises the actual local ONNX and SQLite retrieval path. These checks measure retrieval and citation wiring. Evaluate factual grounding on fresh questions when preparing a public release.

For a live smoke test, ask whether an Egyptian study compared loans and grants for small businesses and check that the answer opens the study in the sources panel. With web search enabled, run `rag/tests/decisions/benchmark.py` with `--cases rag/tests/decisions/web_search_holdout.txt` to compare local, web and clarification routes.

Public corpus rebuilds stage the SQLite evidence and vector files together before changing the active index pointer. A running server keeps its current public snapshot until restarted. Previous public index generations are retained for readers using those snapshots.

## Local API

| Route | Purpose |
| --- | --- |
| `GET /` | Chat interface |
| `GET /api/status` | Index size, configured provider and model, and generator readiness |
| `POST /api/chat` | JSON with `question`, optional `session` or legacy `previous_questions` and optional ISO-3 `country` |
| `POST /api/company/evidence` | Local lookup in a reviewed company profile |

The server binds to loopback. A public deployment needs its own authentication, quota controls, live-source policies and review of how user data is handled.
