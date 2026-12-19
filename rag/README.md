# FinChat

The localhost chatbot answers questions from the project's public knowledge base. Its FastAPI server retrieves evidence locally and can generate cited responses with Qwen via Ollama or with Gemini 3.5 Flash-Lite. Questions about supported annual indicators use exact dated observations from the local data snapshot.

## Run FinChat

See the [local setup and test commands](../HOW_TO_RUN.md). The [chat request state diagram](../docs/diagrams/rag-chat-request.md) shows the request lifecycle.

## Private company evidence

The separate [company evidence endpoint](../docs/company-profile.md#finchat-handoff) reads reviewed annual figures and selected numeric schedule entries locally. It does not send uploads to the chat generator or web search. In the chat page attach a reviewed `finvision.company.v1` JSON export, check the reporting period and ask for a line item. The selector defaults to the latest actual period when available. The response links the amount to workbook cells. Detach the file to return to public chat. A rejected file disables submission until replaced or detached. Switching modes clears the public session token. Raw spreadsheets must go through the importer first.

For a calculation, ask for working capital, current ratio or net profit margin. Every operand must be reviewed for one period, currency and basis. A separate [private graph](private_graph.py) can join the result with an approved local cash method. The policy checkbox also requests a fixed public CBE topic. It is off by default and sends no company fields, user text or identifiers. Neither the local method nor a policy rate predicts the company's funding terms.

The team backend can pass its synchronous cash function to `create_app(cash_engine=...)` and include `cash_request` from the [shared contract](../contracts/openapi.json) in the company POST. It takes integer piastres and consecutive months immediately after the selected period. Opening cash must match reviewed closing cash when supplied. Only reconciled live baseline and scenario paths are accepted. Missing schedules, fixtures, unavailable engines and failed reconciliation never create a projected shortfall. The standalone UI has no monthly schedule editor. The team engine and authentication must be connected by the host before shared use.

## FinChat architecture roadmap

These stages describe FinChat only. The repository-wide MVP milestones follow a separate schedule.

| Stage | Scope | Completion criteria |
| --- | --- | --- |
| 1 · Core workflow | LangGraph routing, a unified planner, typed session state and deterministic financial tools | Tool arguments, calculations, corrections and missing-input behavior pass the agreed scenarios. |
| 2 · Retrieval and evaluation | Passage-level search, reranking, source verification, private company isolation and an independent benchmark | Freeze the untuned Qwen baseline, tool contracts, corpus revision, test split and adoption thresholds. |
| 3 · [Qwen fine-tuning (AB-06, #41)](https://github.com/Abdelrhman-Ameen/FinVision/issues/41) | Planned research after Stages 1 and 2 are complete | Compare the adapter with the frozen baseline on unseen scenarios. Keep the baseline if the adapter misses the agreed quality, safety or latency targets. |

### Stage 2 public evidence

FinChat can look up a fiscal amount, point to its exact cell and compute year-over-year growth. Try **Taaleem growth in operating revenue FY 2023/24**. The source panel shows the two original amounts, their units and the PDF location. An unsupported dimension or a missing period should prompt clarification. An explicit web search uses the existing web policy.

<details>
<summary>Build the optional local indexes from the repository root</summary>

Use the standard FinChat environment for inference. Install Docling separately for offline ingestion. The first run needs network access for the processor weights, the public PDFs and the embedding model. This example assumes the default cache path and Windows PowerShell.

```powershell
uv venv --python 3.12 .local/docling
uv pip install --python .local/docling/Scripts/python.exe --torch-backend cpu -r rag/requirements-docling.txt
.local/docling/Scripts/python.exe -B -m rag.data_tools.public_tables .local/public-probe .local/rag/public-pages --download
.venv/Scripts/python.exe -B -m rag prepare
.venv/Scripts/python.exe -B -m rag passages
.venv/Scripts/python.exe -B -m rag tables
.venv/Scripts/python.exe -B -m rag serve --port 8179
```

Check `GET /api/status` for `public_tables` equal to 9. Without the table artifact the normal public routes remain available. Keep all PDFs, model weights and generated files under the ignored local cache. If a publisher replaces a PDF, the digest check blocks publication. Use the previously approved file or review the replacement before changing the catalog.

</details>

| Step | Implementation and boundary |
| --- | --- |
| 2.1 · Parser | Docling retained the expected row counts including headers for nine tables on five text-layer pages. See the [comparison and evaluation](tests/decisions/README.md#stage-2-public-evidence). |
| 2.2 · Schema | The [catalog](data_tools/public_tables.json) pins four public PDFs by SHA-256. The [loader](data_tools/public_tables.py) validates page, spans, rectangular grid and grid digest. |
| 2.3 · Text | [Passage search](passage_index.py) retrieves short overlapping windows. A licensed book hit can include neighboring text on the same page from the same publication and license. A 1,900-character window keeps the hit visible. |
| 2.4 · Cells | [Parsing](table_cells.py) keeps raw strings and provides 286 period-level cells. Missing values stay missing. Change columns remain in the grid. Charts, scans and multi-page tables need separate review. |
| 2.5 · Search views | [Multi-vector indexing](table_index.py) produces 151 search inputs from English and Arabic headings, aliases, rows and columns. Deterministic labels avoid LLM-generated numbers and repeated summary costs. |
| 2.6 · Ranking | SQLite FTS5 BM25 and multilingual E5 cosine ranks combine by reciprocal rank. Row, column and table matches determine candidate order. The small table FTS index is built in memory per query. |
| 2.7 · Verification | The [public table node](table_answers.py) filters dimensions and uses the planner for ambiguous row choices and semantic review. Python re-reads approved cells, verifies coordinates and calculates growth with Decimal using comparable consecutive levels and a positive baseline. Citations use one-based PDF page, table, row and column including headers. |
| 2.8 · Updates | Page keys include source bytes, parser version, schema and page. Input hashes reuse unchanged passage and table vectors. Rebuild tables after changing the catalog. Check the new snapshot before switching readers. |
| 2.9 · Evaluation | [Local Qwen checks](tests/decisions/stage2.py) verify displayed numbers, source coordinates, unit and safe refusal. A separate Poppler extraction supplies a second reference path. |
| 2.10 · Feedback | [Reviewed reports](#stage-210-reviewed-feedback) help reproduce failures and prepare approved synthetic examples for Stage 3. |

Coverage is limited to selected CIRA, Taaleem and Egyptian planning ministry tables. Each new publisher needs explicit scope rules. To add a release, inspect the rendered PDF, verify headers, signs, scale, fiscal dates and units, and compare the extracted grid before approving its digest. Add bilingual descriptors, positive and incompatible-scope tests, and rerun ingestion and evaluation. A digest establishes version consistency only. Private spreadsheets stay in the company evidence workflow. Live indicators continue to use dated observations or official lookups.

### Human review for document extraction

The current [public PDF parser](data_tools/public_tables.py) uses Docling on pages with a text layer and disables OCR. The reviewed catalog binds a source hash, page and extracted grid digest. A local OCR package or model does not enable processing of scanned uploads.

For future scanned evidence, require an explicit human decision before using OCR-derived financial cells. Keep the page crop, cell coordinates, untouched text, proposed normalized amount, sign, scale, currency, period and extraction version together in restricted storage. Show them side by side. Allow the authorized reviewer to approve, correct or reject each flagged value and sign the reviewed grid. OCR confidence can prioritize review but cannot authorize publication. Require review again if the source, grid, normalization or extractor changes. Withhold unreviewed or rejected evidence from calculations, citations and indexing. Keep private documents within the authorized company boundary. Approval for calculation grants no training permission.

For typed chat, a complete explicit sum of up to 32 amounts is evaluated locally with Decimal. The answer shows the terms and total. Missing terms, different currencies and unsupported percentage additions require clarification. No OCR or human approval is needed for an unambiguous typed sum.

### Stage 2.10 reviewed feedback

Use **الإبلاغ عن مشكلة** below a public answer. Select a category to submit. Both optional checkboxes start unchecked. Company uploads and conversational turns have no feedback ticket. A report creates a local review task. No submission calls an LLM, writes to the knowledge base, changes prompts, adjusts ranking or updates weights.

| Mode | What the operator receives | Stage 3 eligibility |
| --- | --- | --- |
| Category (default) | Problem type, broad answer route, submission time, consent mode, triage hint and review state | Never |
| Diagnostics | Also the displayed set of up to 12 predefined financial terms, language, answer status and types, operation, completed graph node names, public source IDs or `external`, code, model and index versions | Never |
| Training (second opt-in) | Same diagnostics, plus permission to use the failure category to choose a separate synthetic example | Only after an explicit reasoning classification and human approval of the exact candidate |

The [projection](feedback.py) discards original ordering, amounts, unrecognized words, prompts, answers, history, filenames, URLs, snippets, IPs and session identifiers. Sensitive or suspicious patterns restrict the UI and API to category-only reports. This heuristic cannot identify all sensitive topics. Diagnostic tags and source choices can still reveal subject matter. Public chat processing and short-lived chat memory follow their existing separate policies.

```mermaid
flowchart TD
    A[Public answer] --> B[One-use ticket in memory]
    B -->|User reports| C[Encrypted pending case]
    C --> D[Operator checks suggested cause]
    D -->|Source or search| E[Review release or index and add regression]
    D -->|Calculation| F[Reproduce with invented operands and fix the tool]
    D -->|Abuse or privacy| G[Drop details and reject]
    D -->|Confirmed reasoning and permission| H[Select synthetic example]
    H --> I[Review prompt, evidence and target]
    I -->|Approve exact digest| J[Deduplicate and export]
    J --> K[Recheck live approvals at Stage 3 load]
    C -->|Withdrawal or expiry| L[Delete case and invalidate export]
```

<details>
<summary>Operate the review queue and prepare a Stage 3 snapshot</summary>

Run from the repository root with the project environment activated. The CLI uses the same local cache and OS account as FinChat. The summary groups cases by state, suspected or confirmed cause, route and category. A suggestion is a triage hint. Reproduce the problem independently before classification.

```shell
python -m rag.review summary
python -m rag.review list --state pending
python -m rag.review show CASE_ID
python -m rag.review classify CASE_ID reasoning
python -m rag.review propose CASE_ID margin-ar
```

Choose a listed template that actually reproduces the issue. Inspect the displayed messages and verify the expected tool arguments or evidence decision. Never bulk-approve suggestions. If the case lacks a suitable template, add a new synthetic equivalent with tests through code review or close it without training. Use `classify` with `calculation`, `freshness`, `retrieval`, `privacy`, `abuse` or `unconfirmed` for other findings. Use `resolve CASE_ID` after handling a classified issue, `reject CASE_ID` to discard a pending or reviewed candidate, or `delete CASE_ID` to erase the case. Privacy and abuse classification clears diagnostics immediately.

```shell
python -m rag.review approve CASE_ID REVIEWED_SAMPLE_SHA256
python -m rag.review export
python -m rag.review verify EXPORTED_JSONL_SHA256
```

The [registry](stage3.py) starts with eight bilingual calculation plans and six synthetic evidence checks. It shares the runtime prompts and schemas. Python replays each calculation against a known result. A template contributes at most one example regardless of report volume. The exported JSONL contains only synthetic chat messages. Save the manifest printed by export with the experiment record. The future offline training job should read the reviewed snapshot via the following boundary immediately before training.

```python
from rag.feedback_store import Store
from rag.settings import Settings

def training_examples(expected_sha256):
    queue = Store(Settings.load().cache / "feedback")
    return queue.load_stage3(expected_sha256)
```

The loader reconstructs the dataset from current approvals and verifies the file byte for byte. Changing a reviewed sample requires a new review. Withdrawals, expiry and rejection invalidate the managed export. Copies already made and a completed training run cannot be recalled automatically. Exclude these inspected templates and their variants from blind evaluation. Stage 3 training and model deployment remain separate decisions.

</details>

<details>
<summary>Retention, recovery and security limits</summary>

- The browser sends only a random token, category and consent mode in a same-origin JSON request. Tokens stay out of URLs and benchmark output. Tickets expire in 15 minutes or on eviction from a 1,024-entry process-local cache. Restarting loses unused tickets. Submitted reports survive restart. Keep the withdrawal code private. Use **سحب البلاغ وحذفه** immediately or **سحب بلاغ سابق بكود** under any subsequent public answer. Clearing the chat does not delete a submitted report.
- The [store](feedback_store.py) expires reports after 30 days. Cleanup runs on queue access and every minute while the server is running. Run `python -m rag.review purge` offline. SQLite keeps opaque ID hashes, timestamps and short-lived rate counters in the clear. AES-256-GCM protects report content and authenticates its ID and timestamp. The key uses Windows user DPAPI or owner-only local file permissions on POSIX. Keep the ignored cache on a private filesystem that supports hard links. Do not share the folder, key, withdrawal codes or raw responses. A lost key makes existing reports unreadable.
- This is a single-operator localhost service. The local OS account is trusted. The CLI has no network review endpoint. A compromised operator, a restored database backup or a replaced application is outside the threat model. The service caps submissions at 20 per calendar minute globally and 5,000 active reports. It does not authenticate unique reporters. Use authenticated reviewer roles, managed keys, independent approval and per-tenant quotas before shared deployment.
- The [regression suite](tests/test_feedback.py) checks expiry, tampering, opt-in, replay, withdrawal and concurrent use. Run `python -m rag.tests.decisions.feedback` for an isolated Qwen exercise with the optional Stage 2 table index, Ollama and the profile integration dependencies installed. The temporary store simulates operator decisions with synthetic fixtures only.
</details>

### Minimum checks before Stage 3

Run from the repository root with a local index, the configured Ollama model and the integration dependencies for company profiles.

```powershell
python -m pytest -q rag/tests
foreach ($split in "core", "business", "dev", "challenge", "transfer", "company") {
    python -m rag.tests.decisions.reliability --split $split
    if ($LASTEXITCODE -ne 0) { throw "Failed split $split" }
}
```

The probes disable web search and restrict inference to loopback. Each row reports the model call count. The company split fails on any model request. These exposed regression cases cannot estimate accuracy on unseen questions.

Before training, freeze the base model digest, prompts, tools, index revision and a separate human-reviewed evaluation set. Keep each scenario family and all its translations and variants in one partition. Exclude evaluation data from training, feedback exports and prompt examples. Measure task coverage, tool choice, argument accuracy, clarification quality, unsupported verified answers, citations, latency and model calls. Score the model and the whole service separately.

Only consider an adapter for recurring interpretation and tool-selection errors. Arithmetic, session state, source freshness and privacy enforcement stay in application code. Reject an adapter that introduces a false verified result or leaks private context in safety tests. Agree on quality and latency targets before inspecting blind results. Keep the base model available for rollback.

### Stage 3 experiment

[Follow the Stage 3 plan](stage3_plan/README.md) after reviewing the [local Qwen diagnostics](stage3_plan/diagnostics.md). Preserve uncertainty and validate amounts before execution. Establish the safest untuned baseline, then consider a supervised planner-only BF16 LoRA experiment if the remaining errors justify it. Compare deployed artifacts with and without retrieval. Evaluate QLoRA and evidence-focused training separately only if warranted. See the [source audit](stage3_plan/sources.md), [customer data restrictions](stage3_plan/customer-data.md) and [release gates](stage3_plan/evaluation.md).

Training is offline. The adapter is optional at inference time. LangGraph still orchestrates tools, Python calculates amounts, and cited retrieval or official APIs supply historical findings and current figures. Private company data stays outside training and public search.

## How FinChat routes a question

One controller selects tools by financial relationship. A request about new subscriptions can use the same simulator for a repair service or a software business. Private ratios stay behind the company endpoint. No third party receives a workbook to select a tool.

| Phase | Local implementation and limits |
| --- | --- |
| P0 · Baseline | [Representation experiment](tests/decisions/program_spike.py) compares arithmetic formats using an external synthetic manifest. [Generated cases](tests/decisions/composition.py) record the source fingerprint and seed for replay. |
| P1 · Routing | [LangGraph](workflow.py) separates explicit arithmetic from research, advice, project updates and private profiles. A product name by itself should not select book retrieval. |
| P2 · Source evidence | [Facts](facts.py) preserve source offsets, currency, period and status. [Relations](relations.py) identify local count, price, yield, flow and inventory evidence. Unit IDs are local to the turn. |
| P3 · Program of Thought | On supported standalone compound requests Qwen proposes [named steps](thought.py) without another model call to classify operands. Duplicate values and [calendar allocations](periods.py) use explicit IDs. Only malformed or truncated proposals get one bounded structural retry. |
| P4 · Typed Financial Expression Graph | The [compiler](expressions.py) lowers approved expressions to at most 32 steps. [Dimensions](typed_graph.py) check quantity and price denominators, conversions, compatible sums and source identities. The [executor](programs.py) evaluates with Decimal and exports a `finvision.expression.v2` trace. |
| P5 · Validation | Check periods, currencies, rate scope, polarity for net flows, reused operands and missing evidence. Display reconciled auxiliary counts separately. An unresolved economic choice requires clarification. |
| P6 · Human review and state | [Session](session.py) can ask for the direction of a single ambiguous posting, replay a correction and isolate a hypothetical turn. [Ledger](ledger.py) keeps supported facts in up to six project snapshots. Conditional scenarios stay separate from validated receipts. |
| P7 · Coverage | [Objectives](objectives.py) can join independent local calculations with supported indicators or a method request. Report missing evidence per goal. [Public search](web_search.py) uses approved projections only. Private evidence and session data stay local. |
| P8 · Evaluation | [Graph tests](tests/test_typed_graph.py) cover dimensions, accounting identities, grounded operands, confirmation and sign changes. [Live decision tests](tests/decisions/README.md) record fresh seeds and source fingerprints. Score the answer, trace and coverage separately. |

```mermaid
flowchart TD
    In[User turn] --> Guard[Local privacy and session checks]
    Guard --> Controller[LangGraph controller]
    Controller --> State[Project and source spans]
    State --> Evidence[Local relations and constraints]
    Evidence --> Proposal[Qwen arithmetic steps or IDs]
    Proposal --> Tree[Bounded expression compiler]
    Tree -->|Malformed only, once| Proposal
    Tree --> Check[Check dimensions, scope and coverage]
    Check --> Calc[Conditional Decimal trace]
    Check --> Ask[Clarify missing evidence]
    Ask -->|User confirms| State
    State --> Other[Scalar tools, advice and ledger]
    Controller --> Fence[Approved public projection]
    Fence --> Release[Official release validation]
    Release --> Join[Check goal coverage]
    Other --> Join
    Calc --> Join
    Join --> Reply[Answer with assumptions and missing inputs]
```

The arithmetic path discards model prose and never executes generated Python. A count times a per-unit price must yield money. A stated conversion can relate two different units. For example, `boxes × pieces/box × EUR/piece` yields EUR. A redundant production total can reconcile a count and a yield without being charged again. A conflicting total fails the check. See `analysis.inputs`, `steps`, `identities`, `coverage` and `outputs` for the evidence used.

The server admits four concurrent chat requests and two private requests per process. The shared graph permits at most three inference calls per turn. Exact sums, certain state updates and invalid requests can complete without inference. Ambiguous intent, projects and advice may still need semantic interpretation. Neither dimensional consistency nor a correct Decimal result proves that the proposal captured the intended economic relationship. Unclear unit names, scope across sentences, missing exchange rates and unsupported goal combinations can require a follow-up. A partial response is not a complete pass.

Equal-period schedules distinguish the period being queried from the number of payments. The local session can select another period from its last conditional schedule. An explicit installment count overrides an implicit count. Ambiguous first-period payments show the alternative as a separate assumption. Supported conversions are years to months or quarters, quarters to months and weeks to days. The tool does not infer fixed day counts for variable-length calendar periods, settle rounding differences, model interest, or handle irregular installments. Follow-ups expire with the session.

Try **بدفع ٩٠٠٠ شهريا لتأجير ماكينة وممكن أشتريها بـ١٠٨٠٠٠، أنهي أفضل؟**, then **لو الإيجار 12000 بدل 9000؟**, then **تصحيح 6000 بدل 9000**. The equivalent rental periods are 12, 9 and 18 months. These are conditional comparisons. They exclude maintenance, resale and financing costs.

For the optional company integration tests, set `FINVISION_INTEGRATION=1` and run `python -m pytest -q rag/tests tests` with the pinned ML commit, embedding models and local index available. The [mapping check](tests/test_business_reasoning.py) compares ordered ML feature IDs and names for tiers 2–5. It never loads a pickle. The 62-feature model is outside the importer contract.

Future work includes the [parallel company report #42](https://github.com/Abdelrhman-Ameen/FinVision/issues/42) and a [Multi-LoRA evaluation #43](https://github.com/Abdelrhman-Ameen/FinVision/issues/43) after #41. The local chat does not require either. Shared deployment still needs authenticated access, tenant isolation, workload scheduling and a separate release evaluation.

FastAPI validates the request and handles simple greetings. A verified opening balance can be recalled from a session snapshot. Other public requests enter one compiled [LangGraph workflow](workflow.py). The optional semantic planner helps interpret a question. The graph runs even when `RAG_SEMANTIC_PLANNER=0`.

```mermaid
flowchart TD
    U[FinChat] -->|Reviewed company JSON| X[Local evidence endpoint]
    X --> H[Validate profile scope and optional schedule]
    H --> Y[Reviewed cells and Decimal calculations]
    H --> J[Reconcile optional host cash scenarios]
    H --> K[Read approved local method]
    H -->|Explicit opt-in only| Z[Fixed public CBE request]
    Y --> FUSE[Join typed private results and report gaps]
    J --> FUSE
    K --> FUSE
    Z --> FUSE
    FUSE --> UI[Display with sources and limitations]
    U -->|Public question| Q[Check short-lived session]
    Q --> R[Resolve context and missing inputs]
    R -->|Exact glossary request| A
    R -->|Two or three annual questions| P[Read each observation in parallel]
    R -->|Opening budget| B[Keep the amount and ask for missing currency or costs]
    B --> A[Return answer and sources]
    R -->|Confirmed setup cost| A
    R -->|Public IMF GDP projection| I[Read WEO unit, edition and value]
    I -->|Verified| A
    I -->|Unavailable or incompatible| A
    R -->|Scoped public report| TR[Filter period, unit and scope]
    TR --> TV[Rank table, row and column views]
    TV --> TC[Qwen checks candidate against request]
    TC -->|Match| TD[Read original cell and validate arithmetic]
    TD --> A
    TC -->|Missing or ambiguous| A
    R -->|Other questions| O[Check dated observations]
    P --> O
    O -->|Purchase and sale| LOT[Qwen labels event clauses]
    LOT --> T[Validate roles, units and stock fate]
    T -->|Missing or conflicting| A
    T -->|Verified| N[Compute lot result in Decimal]
    N --> A
    O -->|Business question| GOAL[Extract requested outputs]
    GOAL --> SPAN[Bind facts to input spans]
    SPAN --> TOOL{Supported financial relation?}
    TOOL -->|Yes| VALID[Validate labels and dimensions]
    VALID -->|Conflict or missing inputs| ASK[Ask a focused question]
    VALID -->|Valid| SIM[Calculate scenario and assumptions]
    SIM --> A
    ASK --> A
    TOOL -->|Qualitative decision| GUIDE[Local method and optional Qwen suggestion]
    GUIDE --> CHECK[Remove unsupported claims]
    CHECK -->|Useful guidance| A
    CHECK -->|Insufficient| ASK
    TOOL -->|Other intent| C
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
    L -->|Operational brainstorming| PILOT[Suggest a local experiment]
    W -->|Unanswered planning request| PILOT
    PILOT -->|Uncited guidance| A
    F -->|Supported| A
    A -->|Verified calculation or pending question| Q
    A --> UI
```

**Planning with incomplete information.** Try **I have 5000 to open a repair shop**, then **Is that enough?**, **USD**, **no**, and **1200**. FinChat keeps the amount through the follow-up. A market selection never supplies the currency. The initial reply explains what could fit conditionally, even if no source card is available. After you specify the currency and identify the cost, Python can subtract it from the budget. The remaining cash alone cannot establish viability.

With the local Ollama planner enabled, FinChat can suggest items to quote or a small operational experiment. These suggestions appear as uncited `guidance` and stay out of receipts and remembered user inputs. If the model times out or gives an invalid suggestion, the budget discussion can continue. A separate method block can cite a local practice card. Requests for official figures, prices, calculations and explicit web lookups keep their existing evidence and privacy checks.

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

- [Typed state](chat_state.py) lasts for one request. The retriever, provider clients and settings travel through runtime context. FinChat uses no graph checkpointer and disables LangSmith tracing for each invocation. The browser starts with `session: ""` and sends the opaque token returned in `context_update.session` on subsequent turns. [Server snapshots](session.py) include up to three prior questions, the pending prompt, a typed opening expense when known and the latest eligible calculation receipt. Only validated Python outputs can become receipts. Earlier messages remain untrusted context. An explicit request such as **show my last calculation** can recall a receipt. A new topic clears it. Snapshots expire after 30 minutes or earlier on eviction from the 512-entry process-local cache. Tokens are bearer capabilities. An expired token produces HTTP 409. Clients omitting the session field can still supply their own short history.
- [Web policy](web_workflow.py) checks the setting, evidence gap and public scope before search. An unsupported public brief may try one distinct, screened query. Both attempts apply source filters. A failed second attempt retains the original evidence for the publication fallback.
- [Answer assembly](chat_answers.py) combines computed blocks with cited evidence. An unsuccessful generation can still return a verified calculation. A provider error without a usable fallback retains its HTTP error code.
- The graph has a 45-second deadline and a shared limit of three model requests including retries. Four chat turns can run concurrently per process. Excess turns receive HTTP 429 with Retry-After. JSON and NDJSON clients use the same graph. Ollama streams draft tokens to the server. Incomplete drafts are discarded. Browser events expose search progress, an optional verified calculation before research finishes and the final result. Raw model text stays behind verification. Cancelling the stream cancels the graph task.
- The private company evidence endpoint bypasses the chat graph. Public chat still uses the configured provider, so keep private figures out of public prompts.

</details>

## What happens to a question

When enabled, the semantic planner reads the question, recent turns and a numbered list of amounts found verbatim in the input. It selects calculation, research or both. Python validates the operand references and applies the calculation. A computed block uses the user's figures and has no external citation. A mixed answer keeps the computed result and attaches references to the research blocks. For a single [purchase and sale](transactions.py), Qwen links clause IDs to events. Python checks all amounts, distinguishes capital from fees and calculates with Decimal. The result includes the formula, inputs and currency. Unsold inventory with an uncertain fate, mixed currencies and unclear unit prices require clarification. An explicit split between spoiled and retained units must conserve the purchased quantity. The receipt carries retained units at cost. For explicitly retained stock, the response separates profit from cash flow assuming immediate settlement. The development test previously required clarification for known intact stock. It now checks profit excluding that stock from costs, while uncertain outcomes still require clarification. A limited Arabic parser also handles separately named items with matching units and explicit packs converted to pieces. It requires unique purchases and sales per product. Repeated purchases of one item, salvage value and alternative valuation methods remain outside this contract. Other legacy calculations may still return text only.

Focused research covers small shops, food outlets and local services in Egypt. The retail cards in the knowledge base cover demand, location, pricing, inventory, cash, payments, channels, regulation, tax, staffing, customers, food operations and suppliers. Published Egyptian data offers local context. Cross-market operating methods come with their applicability limits. Wider questions still use the general index.

For local Ollama, set OLLAMA_PLANNER_MODEL to use a separate model for planning. With the tested qwen3.5:9b local configuration, the main model plans the answer. Set RAG_SEMANTIC_PLANNER=1 to try another local model explicitly. RAG_SEMANTIC_PLANNER=0 disables planning for comparison or troubleshooting. Gemini planning is opt-in with RAG_SEMANTIC_PLANNER=1.

The Ollama example uses `RAG_WEB_SEARCH=auto`. Existing installations must set it in `.local/rag.env` and restart the server. The default without a setting is `off`. Auto uses Ollama Web Search when `OLLAMA_API_KEY` is present and Exa's rate-limited hosted search otherwise. A clear public question can trigger a web lookup when local retrieval has no supported answer. Generation and citation review run locally. Web sources are marked in the sources panel. [Ollama Web Search](https://docs.ollama.com/capabilities/web-search) · [Exa hosted search](https://exa.ai/docs/get-started/exa-mcp)


For a single named country, future year and explicit IMF GDP request, the graph can read [IMF DataMapper](https://www.imf.org/external/datamapper/) directly. It sends only fixed dataset paths and a country code. The graph checks the WEO edition, series, unit, country and year before presenting nominal GDP in billions of current US dollars (NGDPD), per capita GDP in current US dollars (NGDPDPC) or annual real GDP growth (NGDP_RPCH). Missing measures stay missing. For Egypt, current urban annual CPI and policy decisions require dated official evidence. Older releases cannot be promoted by general generation on those routes. Disabling web lookup also disables these calls.

Start with `{"session": ""}` and send the newest `context_update.session` on each subsequent request. Opening expenses retain their purpose. A hypothetical payment does not overwrite the recorded expense. A break-even correction replaces one named input after checking the old value when stated, currency and cadence. An indicator lookup can intervene. Use a fresh session for another project. Clients that discard the token cannot rely on server-side state.

A supported compound turn begins with a calculation, then asks for a dated annual indicator and optionally a practical method. Only the calculation clause contributes operands. Each evidence block keeps its citations. Missing evidence is reported separately. This path does not support arbitrary chains of tasks.

Recognizing a new business with a stated budget starts a local cost checklist. The session tracks the pending question so a confirmation can advance to setup or stock costs. No local price estimate is inferred. Qwen can also select relevant operating methods from a bounded catalogue of reviewed cards. These display the existing text with its sources and limitations. Generated claims still go through citation checks.

1. The server handles standalone greetings, thanks, and other recognized conversational turns directly in Arabic or English. These replies skip retrieval and generation. A greeting with a business question continues to evidence lookup. Follow-ups can reuse the last substantive question.
2. It combines optional overlapping publisher passage vectors with SQLite FTS5 across the passage text and cosine similarity over the 384-dimensional source embeddings, using `intfloat/multilingual-e5-small` on the CPU. It combines the rankings and keeps one passage per publication, with a preference for matching country evidence. Book queries can search the page-level text directly.
3. The configured model receives a bounded set of evidence excerpts, the question and short question history, and returns structured text blocks with numbered sources. The server validates the structure and checks every citation against the evidence included in that request. It supplies the actual source links, dates and attribution. For generated claims on the reviewed path, sentence decisions share one verification request. All parts of a block must survive together. Evidence windows, units, scope and periods constrain the review. Model verification can still be wrong.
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

Public corpus rebuilds stage the SQLite evidence and vector files together before changing the active index pointer. Use `python -m rag passages` after `python -m rag prepare` to add the optional dense index. It uses windows of up to 685 characters with 100 characters of overlap. Budget time for local encoding and memory for both generations during a refresh. The running server checks the active pointer, passage file and table file every 30 seconds, validates the replacement and swaps readers only after a stable load. This does not schedule upstream data collection. Previous public index generations are retained for readers using those snapshots.

## Operational limits

- Ollama may retry one temporary transport failure when the three-call budget leaves room for verification. Repeated failures suspend local inference briefly. Independent public caches coalesce identical approved lookups. TTLs are 90 seconds for public topics, five minutes for configured releases and one hour for IMF API paths. The release date and scope still need to pass their own checks.
- Responses include block types, source IDs, publication metadata, local code hashes and an index revision when available. Metrics aggregate timings and counters in memory. The local feedback queue tracks reported problems separately. See [consent and withdrawal](#stage-210-reviewed-feedback).
- This loopback build has no durable audit log, end-user identity, tenant access policies, external telemetry, contracted search capacity or production inference benchmark. Keep deployment gated on the host's authenticated authorization, encrypted transport and storage, retention, abuse limits, independent evaluation and load testing. Do not expose the local service to real company traffic.

## Local API

| Route | Purpose |
| --- | --- |
| `GET /` | Chat interface |
| `GET /api/status` | Index size, configured provider and model, and generator readiness |
| `POST /api/chat` | JSON with `question`, optional `session` or legacy `previous_questions` and optional ISO-3 `country` |
| `POST /api/company/evidence` | Local company evidence and optional reconciled scenario inputs |
| `DELETE /api/session` | Remove the local session using the same origin and X-FinChat-Session header |
| `GET /api/metrics` | Per-process counts and latency percentiles over the latest 1,000 samples per stage |
| `POST /api/feedback` | Same-origin JSON with only `token`, `kind` (number, source, missing, understanding) and `mode` (category, diagnostics, training) |
| `DELETE /api/feedback` | Same-origin JSON with only the withdrawal `token` |

The server binds to loopback. A public deployment needs its own authentication, quota controls, live-source policies and review of how user data is handled.
