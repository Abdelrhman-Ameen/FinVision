# FinVision architecture

## First usable release

The MVP helps a founder in Egypt answer “When does my cash fall below my safety floor if customers pay later, and which assumption should I test next?” The default demo opens a synthetic EGP example. A founder can also enter a monthly schedule. They compare the baseline and scenario, inspect the reason behind each action, and choose whether to preview a change. The app displays a historical one-year Polish bankruptcy benchmark on a separate tab with its scope and evidence.

The local demo works without provider accounts. FinChat is an optional market evidence view behind a feature flag. Excel/CSV import, authentication, persistent accounts, public hosting, automatic financial actions and open-ended web search belong to follow-up scope. Real company records need a separate data handling plan before any shared or hosted use.

## What is already available

| Evidence | Use in the MVP |
| --- | --- |
| [Shared datasets](../data/README.md) | Use the one-year Poland observations for the research benchmark. Use dated World Bank context as optional evidence. |
| [ML baseline snapshot](https://github.com/Abdelrhman-Ameen/FinVision/tree/reference/ml-baseline) | Audit the existing feature tier notebooks, reports and saved models before adopting an artifact. The snapshot is an experiment and has no agreed serving interface on main. |
| [FinChat snapshot](https://github.com/Abdelrhman-Ameen/FinVision/tree/reference/finchat) and [historical PR](https://github.com/Abdelrhman-Ameen/FinVision/pull/7) | Review and adapt the existing retrieval and citation interface when enabling the optional evidence route. The core dashboard can run with this route disabled. |
| [Phase 1 board](https://github.com/users/Abdelrhman-Ameen/projects/1) | Reference the team's earlier work. Track this MVP through its own milestones. |

Earlier CI and diagrams are preserved in the [RAG CI snapshot](https://github.com/Abdelrhman-Ameen/FinVision/tree/reference/rag-ci) and [UML snapshot](https://github.com/Abdelrhman-Ameen/FinVision/tree/reference/uml). The three team branches are the starting points for current work.

## System flow and owners

```mermaid
flowchart TD
    START["Founder<br/>Cash inputs or market topic"]
    ENTRY["Ahmed · Dashboard input<br/>Stitch design, scenario editor<br/>and research controls"]
    ROUTE["Abdelrhman · FastAPI<br/>Validate inputs and<br/>route dashboard requests"]
    START --> ENTRY --> ROUTE

    ROUTE -->|Cash analysis| CASH["Abdelrhman · Cash simulation<br/>Baseline, scenario, breach<br/>and funding gap"]
    CASH --> ACTIONS["Abdelrhman · Action rules<br/>Metric, reason and<br/>proposed scenario change"]
    ROUTE -->|Historical sample| ML["Tarek · Distress benchmark<br/>Input checks, model score<br/>and scoped explanation"]
    ROUTE -->|Optional evidence| RAG["Abdelrhman · FinChat adapter<br/>Dated citations or<br/>unavailable state"]

    subgraph DATA["Supporting data and offline preparation"]
        MODEL["Tarek · Polish data<br/>Grouped evaluation and<br/>verified model artifacts"]
        PUBLIC["Abdelrhman · Public sources<br/>Knowledge base and<br/>Egyptian economic context"]
    end
    MODEL -.-> ML
    PUBLIC -.-> RAG

    ACTIONS --> RESULTS["Abdelrhman · API results<br/>Amounts, assumptions,<br/>model scope and sources"]
    ML --> RESULTS
    RAG --> RESULTS
    RESULTS --> VIEW["Ahmed · Dashboard<br/>Charts, benchmark, evidence<br/>and action preview"]
    VIEW -->|Founder confirms rerun| ROUTE

    classDef ab fill:#ede9fe,stroke:#6d28d9,color:#1e1b4b;
    classDef ah fill:#dcfce7,stroke:#15803d,color:#052e16;
    classDef tm fill:#ffedd5,stroke:#c2410c,color:#431407;
    class ENTRY,VIEW ah;
    class ROUTE,CASH,ACTIONS,RAG,PUBLIC,RESULTS ab;
    class ML,MODEL tm;
```

Solid arrows follow requests and structured results. Dotted arrows show supporting data. The owner's name is shown inside each component. The dashboard joins results as separate views and preserves source, assumption and model scope.

### Original design and MVP boundaries

| Original architecture | MVP implementation and ownership |
| --- | --- |
| Startup profile, question and financial statement import | Ahmed owns the dashboard editor and public topic inputs. Abdelrhman validates dates, units, schema and request limits. Excel/CSV import and persistent profiles are follow-up work. |
| AI orchestrator and intent router | Abdelrhman owns explicit route dispatch. Natural-language routing and combined requests remain in the full design. |
| Cash-flow simulation and actions | Abdelrhman owns the engine, results and traceable rules. Ahmed owns charts, comparisons, preview and confirmed rerun. |
| Financial model and SHAP | Tarek owns offline validation, the held-out research adapter and explanations when supported. Ahmed presents scope and unavailable states. Real-company scoring awaits appropriate data and validation. |
| Knowledge base, economic context and public web fallback | Abdelrhman owns the optional dated FinChat evidence path. The corpus and World Bank observations support public context. Public search and automatic application of economic scenarios remain follow-up work. |
| Result fusion, LLM response, dashboard and chat | Abdelrhman returns typed results and optional dated evidence. Ahmed displays separate cash, benchmark and evidence views. Combined LLM synthesis and full chat are follow-up work. |
| Release, privacy and verification | Abdelrhman owns the local packaging and release rehearsal, Ahmed the browser and accessibility evidence, and Tarek the model evidence. Cross-team requirement review is tracked in [QA-01 · #31](https://github.com/Abdelrhman-Ameen/FinVision/issues/31). |

[Original architecture diagram](https://github.com/Abdelrhman-Ameen/FinVision/blob/bedab3466c27232a7c00f2182c951a3c7d11d30f/README.md#architecture) · [Requirements and acceptance evidence](requirements.md)

- Use one frontend and a modular Python service with one same-origin container for the first demo. Keep the cash engine and rules as pure functions. Load the optional research bundle once and isolate provider deadlines behind the evidence adapter.
- Use a versioned JSON boundary. React fixture mode, FastAPI mock mode, and the Python adapter can be built independently against the same [API contract](../contracts/openapi.json) and [examples](../contracts/examples.json). Agree changes in a small PR, update fixtures and tests together, and coordinate any breaking changes before merge.
- Treat each request as stateless. Track temporary screen data in memory. Serve the app on loopback for local use, cap payloads and keep request bodies out of logs. Use only synthetic numbers in examples, Stitch and screenshots. Optional provider traffic carries approved public context only. Configure keys on the server.
- Keep model training offline under `ml/`. Serve only verified, versioned artifacts and a small allowlist of held-out research examples. Give the dashboard a stable `demo-polish-001` alias and include its mapping in the release manifest. Keep preprocessing, ordered features and immutable split evidence with each selected version. Disclose missing firm identifiers, cohort and horizon limitations. A score and its explanation have historical research scope.

## Ownership and handoffs

| Proposed path | Owner | Handoff |
| --- | --- | --- |
| `backend/finvision/api/`, `backend/finvision/cash/`, `backend/finvision/actions/`, `backend/finvision/evidence/` | Abdelrhman | App injection point and a real analysis endpoint |
| `frontend/` and UI design references | Ahmed | Fixture UI, live client and reproducible browser checks |
| `ml/` and `backend/finvision/research/` | Tarek | Versioned candidate or abstention, inference parity and release decision |
| `contracts/` | All three | One small reviewed PR per shared change |

The app factory defines an explicit research injection point and Tarek owns its adapter and registration tests. Avoid moving the API router or editing peer-owned modules without agreeing the handoff. Keep PRs small and merge reviewed work to main regularly. Use your branch as a starting point and bring in main before the next issue. A post-merge pull or rebase can pick up the new adapter without waiting to build a fixture-based panel.

## Numeric rules and user actions

- Use integer piastres throughout the API. Display major EGP units in the browser. Accept 1 to 12 consecutive monthly rows. The scenario applies from its one-based start month. Opening and closing balances may be negative.
- For each later applicable row, move receipts to the month at index + delay. Amounts falling outside the schedule are totaled separately. Collections delayed from an earlier row still land on their scheduled month. The total of scenario receipts and deferred receipts must match baseline receipts.
- The eligible payment and FX-exposed payment slices are disjoint subsets of baseline payments. Apply the signed payment delta to the eligible slice, then the FX shock to the FX-exposed slice. Round each signed adjustment to the nearest piastre with ties away from zero. Monthly adjusted payments equal baseline payments plus both deltas.
- Closing cash equals prior closing cash plus receipts less payments. Compute first breach and peak shortfall on monthly closes. A close exactly at the floor is safe. A balance can dip below the floor between modeled month ends. Monthly closes do not capture that breach. Check month ranges, amount caps, slice totals and stop invalid requests with field-level errors.
- Each suggestion has a stable identifier, a reason, and a reference to a computed cash metric. A scenario patch is a reversible experiment that the user previews and resubmits. Cash and changes in cash come from the engine. Optional external text provides context with cited dates and sources and is isolated from numerical decisions.

## Integration and release criteria

1. Each lane starts from the same contract and verifies its own path against synthetic fixtures. Python and browser checks run with optional providers off.
2. The dashboard connects to the live analysis route. The benchmark route returns a tested example or the documented unavailable response. Optional evidence can be off or time out without affecting either core route.
3. A second teammate runs the key-free demo from a fresh checkout and reproduces the example totals and action preview. Review the dataset and model claims, test the narrow layout and error recovery, and attach the tested commit, CI checks and known limits to the release issue.
4. Complete [QA-01 · #31](https://github.com/Abdelrhman-Ameen/FinVision/issues/31) with a pass, evidence link or agreed scope decision for every row.
5. Decide hosting separately once authentication, access scope, secret storage, cost and retention are documented. A local rehearsal is sufficient for this milestone.

[Google Stitch design documentation](https://blog.google/innovation-and-ai/models-and-research/google-labs/stitch-design-md/) · [Dataset attribution](../data/poland/README.md)
