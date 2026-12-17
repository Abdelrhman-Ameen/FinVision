# FinVision architecture

## First usable release

The MVP helps a founder in Egypt answer “When does my cash fall below my safety floor if customers pay later, and which assumption should I test next?” The default demo opens a synthetic EGP example. A founder can also enter a monthly schedule. They compare the baseline and scenario, inspect the reason behind each action, and choose whether to preview a change. The app displays a historical one-year Polish bankruptcy benchmark on a separate tab with its scope and evidence.

The local demo works without provider accounts. FinChat is an optional market evidence view behind a feature flag. Dashboard integration of the [standalone Excel/CSV importer](company-profile.md), authentication, persistent accounts, public hosting, automatic financial actions and open-ended web search belong to follow-up scope. Real company records need a separate data handling plan before any shared or hosted use.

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
    USER["Founder"] --> UI["Ahmed · All product screens<br/>Google Stitch + React"]
    UI --> API["Ahmed · FastAPI backend<br/>Validation, routing and errors"]
    API -->|Scenario| CASH["Abdelrhman · Simulation<br/>Cash paths and funding gap"]
    CASH --> ACT["Abdelrhman · Action rules<br/>Evidence and scenario changes"]
    API -->|Sample ID| ML["Tarek · Inference library<br/>Score, explanation or abstention"]
    API -->|Public topic and year| RAG["Abdelrhman · FinChat<br/>Optional dated evidence"]
    DATA["Tarek · Polish data<br/>Training and evaluation"] -.-> ML
    KB["Abdelrhman · Knowledge base<br/>Egyptian economic context"] -.-> RAG
    ACT --> OUT["Ahmed · Backend integration<br/>Typed results and service status"]
    ML --> OUT
    RAG --> OUT
    OUT --> V["Ahmed · Frontend<br/>Analysis, actions, research and sources"]
    V -->|Confirm a scenario change| API
    classDef ab fill:#ede9fe,stroke:#6d28d9,color:#1e1b4b
    classDef ah fill:#dcfce7,stroke:#15803d,color:#052e16
    classDef tm fill:#ffedd5,stroke:#c2410c,color:#431407
    class UI,API,OUT,V ah
    class CASH,ACT,RAG,KB ab
    class ML,DATA tm
```

Ahmed owns the full application, including all interface designs, frontend behavior, server endpoints, validation, service integration and HTTP error handling. The financial and ML libraries can be tested independently using synthetic examples.

## Product-wide Stitch design

Ahmed owns one Google Stitch design system for the entire product. [AH-01 · #17](https://github.com/Abdelrhman-Ameen/FinVision/issues/17) delivers the screen inventory and linked desktop and mobile prototypes. Each row needs a design reference, entry point, next action and recovery path.

| Journey | Screens and interactions to design | Runtime scope |
| --- | --- | --- |
| Getting started | Welcome, example loader, navigation, help, startup profile and saved profiles | MVP includes synthetic examples and local entry. Saved profiles are planned. |
| Financial input | Manual monthly schedule, Excel/CSV upload, mapping, validation preview and correction | MVP uses manual entry. The [local importer](../src/financial_import/README.md) exports company JSON for future integration. |
| Scenarios and analysis | Assumption editor, baseline comparison, dashboard, charts, tables, breach and funding gap | MVP |
| Actions | Ranked suggestions, rationale, supporting metric, change preview, cancel, confirm and rerun | MVP |
| Model research | Historical example, result, explanation scope, limitations and unavailable model | MVP with an optional model |
| Market evidence and FinChat | Topic and year picker, sources, dated citations, conversation, clarification and retry | Optional public evidence in the MVP. Full chat is planned. |
| Shared states | Loading, empty, invalid, offline, unavailable, failure and retry, keyboard and narrow layouts | Apply to every relevant flow |

Ahmed implements the MVP screens in [AH-03 · #20](https://github.com/Abdelrhman-Ameen/FinVision/issues/20) and checks them against the designs in [AH-05 · #29](https://github.com/Abdelrhman-Ameen/FinVision/issues/29). Planned screens stay in the prototype until their runtime work is approved.

### Original design and MVP boundaries

| Original architecture | Implementation and ownership |
| --- | --- |
| Input validation and intent routing | Ahmed owns FastAPI and every endpoint. The MVP routes explicit requests. Free-text intent detection and combined routing are planned. |
| Simulation and actions | Abdelrhman supplies a pure calculation and action library. Ahmed validates and serves requests, renders the comparison and handles confirmed reruns. |
| Distress model and SHAP | Tarek trains, evaluates and packages the model with scoped explanations. Ahmed integrates the library into the backend and displays research limitations. |
| Knowledge base and market context | Abdelrhman prepares the public evidence library. Ahmed owns provider configuration, timeouts, HTTP responses and source views. Public web fallback is planned. |
| Result fusion, dashboard and chat | Ahmed owns response serialization and every user-facing screen. Combined LLM synthesis is planned. |
| Delivery | Abdelrhman owns CI, packaging and rehearsal. Ahmed verifies the integrated application. Tarek signs off model claims. [QA-01 · #31](https://github.com/Abdelrhman-Ameen/FinVision/issues/31) tracks the shared review. |

[Original architecture diagram](https://github.com/Abdelrhman-Ameen/FinVision/blob/bedab3466c27232a7c00f2182c951a3c7d11d30f/README.md#architecture) · [Requirements and acceptance evidence](requirements.md)

- Use one frontend and a modular Python service with one same-origin container for the first demo. Keep the cash engine and rules as pure functions. Load the optional research bundle once and isolate provider deadlines behind the evidence adapter.
- Use a versioned JSON boundary. React fixture mode, FastAPI mock mode, and the Python adapter can be built independently against the same [API contract](../contracts/openapi.json) and [examples](../contracts/examples.json). Agree changes in a small PR, update fixtures and tests together, and coordinate any breaking changes before merge.
- Treat each request as stateless. Track temporary screen data in memory. Serve the app on loopback for local use, cap payloads and keep request bodies out of logs. Use only synthetic numbers in examples, Stitch and screenshots. Optional provider traffic carries approved public context only. Configure keys on the server.
- Keep model training offline under `ml/`. Serve only verified, versioned artifacts and a small allowlist of held-out research examples. Give the dashboard a stable `demo-polish-001` alias and include its mapping in the release manifest. Keep preprocessing, ordered features and immutable split evidence with each selected version. Disclose missing firm identifiers, cohort and horizon limitations. A score and its explanation have historical research scope.

## Ownership and handoffs

| Proposed path | Owner | Output |
| --- | --- | --- |
| `design/`, `frontend/` | Ahmed | Product-wide Stitch references, responsive React app and browser tests |
| `backend/` | Ahmed | FastAPI app, all HTTP routes, validation, registration of libraries, configuration and integration tests |
| `analytics/cash/`, `analytics/actions/` | Abdelrhman | Cash engine, action policy and independent reference cases |
| `analytics/evidence/` | Abdelrhman | Reviewed public evidence lookup and dated sources |
| `ml/` including `ml/inference/` | Tarek | Offline model, held-out sample manifest, parity tests and release decision |
| Docker, CI and release evidence | Abdelrhman | Local build, offline checks and demo |
| `contracts/` | All three | Reviewed schema and synthetic examples |

Ahmed can start every route with test doubles. Abdelrhman delivers a callable analysis library and Tarek delivers a callable inference library or a documented unavailable result. Ahmed connects both to FastAPI. The optional evidence lookup can be disabled independently.

## Optional payroll stress test

[Tarek’s UGRF study](payroll-stress-test.md) takes a copy of one baseline month plus a fully reconciled synthetic invoice and payment schedule. The research module computes a worst-date witness, tests a partial collection against all allowed payer delays and produces an offline replay. Monthly totals alone cannot determine an intra-month low.

| Boundary | Owner and behavior |
| --- | --- |
| Study input | Tarek validates dates and totals against Abdelrhman’s unchanged monthly baseline. No provider call or model score enters this calculation. |
| Decision and test evidence | Tarek owns the study, solver, CLI and replay verification. The [starter](https://github.com/Abdelrhman-Ameen/FinVision/tree/reference/payroll-stress-test/research/payroll) is a separate reference snapshot. |
| Future application | Ahmed owns any approved Stitch, React and FastAPI implementation. A future view must distinguish missing data, covered, repair found and no single repair. Changing the monthly figures invalidates the old trial. |

The study has no effect on the four API routes, existing scenario patches or the 22 MVP review rows. A secured receipt is a hypothetical timing change. The application never executes a collection.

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
