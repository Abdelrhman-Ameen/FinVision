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

## Runtime

~~~mermaid
flowchart LR
    Founder["Founder with a synthetic or local EGP schedule"] --> UI["React + TypeScript dashboard"]
    UI --> API["FastAPI /api/v1"]
    API --> Cash["Monthly cash engine"]
    Cash --> Rules["Deterministic suggestion rules"]
    API --> Bench["Historical benchmark adapter"]
    Bench --> Bundle["Versioned local model and held-out samples"]
    API --> Evidence["Optional public evidence adapter"]
    Evidence --> FinChat["Reviewed FinChat retrieval"]
    Rules --> API
~~~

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
- Closing cash equals prior closing cash plus receipts less payments. Compute first breach and peak shortfall on monthly closes. A close exactly at the floor is safe. The floor can be exceeded between modeled month ends without being seen by this model. Check month ranges, amount caps, slice totals and stop invalid requests with field-level errors.
- Each suggestion has a stable identifier, a reason, and a reference to a computed cash metric. A scenario patch is a reversible experiment that the user previews and resubmits. Cash and changes in cash come from the engine. Optional external text provides context with cited dates and sources and is isolated from numerical decisions.

## Integration and release criteria

1. Each lane starts from the same contract and verifies its own path against synthetic fixtures. Python and browser checks run with optional providers off.
2. The dashboard connects to the live analysis route. The benchmark route returns a tested example or the documented unavailable response. Optional evidence can be off or time out without affecting either core route.
3. A second teammate runs the key-free demo from a fresh checkout and reproduces the example totals and action preview. Review the dataset and model claims, test the narrow layout and error recovery, and attach the tested commit, CI checks and known limits to the release issue.
4. Decide hosting separately once authentication, access scope, secret storage, cost and retention are documented. A local rehearsal is sufficient for this milestone.

[Google Stitch design documentation](https://blog.google/innovation-and-ai/models-and-research/google-labs/stitch-design-md/) · [Dataset attribution](../data/poland/README.md)
