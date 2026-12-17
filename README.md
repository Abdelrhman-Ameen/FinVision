# FinVision

FinVision is a dashboard for founders in Egypt to compare cash scenarios, see where cash drops below a safety floor, and try actions supported by their numbers. A separate research tab evaluates historical Polish company records. Optional FinChat evidence adds dated public context.

## Start here

1. Install Git and access your GitHub account. Install Python 3.12 for backend and ML work, or Node.js 22 for dashboard work.
2. Clone this repository and switch to your branch below. Open your first issue and read the shared examples.

~~~bash
git clone https://github.com/Abdelrhman-Ameen/FinVision.git
cd FinVision
~~~

Main contains shared data, the project plan, and a proposed interface with synthetic fixtures. The three lanes will add runnable components through reviewed PRs. Existing ML and FinChat experiments are linked in the architecture guide.

[Architecture and scope](docs/architecture.md) · [Requirements](docs/requirements.md) · [Shared data](data/README.md) · [API contract](contracts/openapi.json) · [Synthetic examples](contracts/examples.json)

## Stages

1. [Parallel starters](https://github.com/Abdelrhman-Ameen/FinVision/milestone/2). Freeze the shared API and example. Start the API, dashboard design, and ML audit in parallel.
2. [Working components](https://github.com/Abdelrhman-Ameen/FinVision/milestone/3). Run cash accounting, dashboard fixtures and ML evaluation independently. Each lane demonstrates its component and handles invalid or unavailable inputs.
3. [Integration and demo](https://github.com/Abdelrhman-Ameen/FinVision/milestone/4). Connect the real paths, verify a fresh checkout, review the model gate and rehearse the founder scenario.

## System architecture and owners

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

Solid arrows show request and result flow. Dotted arrows show supporting data. The optional evidence path can be disabled for the local demo. [Architecture and original design](docs/architecture.md)

## Parallel work and integration

~~~mermaid
flowchart LR
    Shared["Day one<br/>Contract and synthetic fixtures"]
    Shared --> A["Backend<br/>API, cash engine and actions"]
    Shared --> B["Dashboard<br/>Stitch and fixture UI"]
    Shared --> C["ML<br/>Audit, evaluate and package"]
    A --> I["Live cash integration"]
    B --> I
    A --> R["Research adapter integration"]
    C --> R
    A --> P["Local demo package"]
    I --> E["Browser and accessibility checks"]
    R --> E
    R --> M["Model release decision"]
    E --> Q["Team requirements review"]
    M --> Q
    Q --> D["Fresh-checkout demo"]
    P --> D
~~~

## Team workstreams

Each lane has five issues and roughly 10 person-days of work. These are estimates for comparing workload, with no calendar deadlines implied. Each person starts at 01 and finishes at 05. The task code gives your order, and the GitHub issue number opens the issue. A native **Blocked by** link marks a required handoff from another owner. Build against the synthetic fixtures while the real component is in progress.

<details>
<summary><strong>Abdelrhman Ameen</strong> · Backend, cash engine and delivery</summary>

[Issues assigned to Abdelrhman](https://github.com/Abdelrhman-Ameen/FinVision/issues?q=is%3Aissue+is%3Aopen+assignee%3AAbdelrhman-Ameen+label%3A%22mvp%3A+finvision%22) · [Working branch](https://github.com/Abdelrhman-Ameen/FinVision/tree/team/abdelrhman-backend)

~~~bash
git switch --track origin/team/abdelrhman-backend
~~~

| Task | Issue | Effort | Required handoff |
| --- | --- | ---: | --- |
| **AB-01** | [#16](https://github.com/Abdelrhman-Ameen/FinVision/issues/16) Start the FastAPI service and enforce the shared contract | 1.5 d | — |
| **AB-02** | [#19](https://github.com/Abdelrhman-Ameen/FinVision/issues/19) Implement deterministic monthly cash-flow analysis | 2.5 d | — |
| **AB-03** | [#22](https://github.com/Abdelrhman-Ameen/FinVision/issues/22) Generate traceable action suggestions from cash results | 2.5 d | — |
| **AB-04** | [#25](https://github.com/Abdelrhman-Ameen/FinVision/issues/25) Package the local app and isolate the optional FinChat adapter | 2 d | — |
| **AB-05** | [#28](https://github.com/Abdelrhman-Ameen/FinVision/issues/28) Run the release gate and rehearse the founder demo | 1.5 d | [AH-05 · #29](https://github.com/Abdelrhman-Ameen/FinVision/issues/29), [TM-05 · #30](https://github.com/Abdelrhman-Ameen/FinVision/issues/30), [QA-01 · #31](https://github.com/Abdelrhman-Ameen/FinVision/issues/31) |

</details>

<details>
<summary><strong>Ahmed Abosdera</strong> · Stitch, dashboard and browser integration</summary>

[Issues assigned to Ahmed](https://github.com/Abdelrhman-Ameen/FinVision/issues?q=is%3Aissue+is%3Aopen+assignee%3AAhmed-Abosedaira+label%3A%22mvp%3A+finvision%22) · [Working branch](https://github.com/Abdelrhman-Ameen/FinVision/tree/team/ahmed-dashboard)

~~~bash
git switch --track origin/team/ahmed-dashboard
~~~

| Task | Issue | Effort | Required handoff |
| --- | --- | ---: | --- |
| **AH-01** | [#17](https://github.com/Abdelrhman-Ameen/FinVision/issues/17) Prototype the founder dashboard in Google Stitch | 1.5 d | — |
| **AH-02** | [#20](https://github.com/Abdelrhman-Ameen/FinVision/issues/20) Build scenario inputs and visual cash-flow analysis | 2.5 d | — |
| **AH-03** | [#23](https://github.com/Abdelrhman-Ameen/FinVision/issues/23) Build action cards and a separate research panel | 2.5 d | — |
| **AH-04** | [#26](https://github.com/Abdelrhman-Ameen/FinVision/issues/26) Connect the dashboard to live cash analysis | 2 d | [AB-03 · #22](https://github.com/Abdelrhman-Ameen/FinVision/issues/22) |
| **AH-05** | [#29](https://github.com/Abdelrhman-Ameen/FinVision/issues/29) Verify complete dashboard journeys and accessibility | 1.5 d | [TM-04 · #27](https://github.com/Abdelrhman-Ameen/FinVision/issues/27) |

</details>

<details>
<summary><strong>Tarek Mohamed</strong> · Model evaluation, inference and research safeguards</summary>

[Issues assigned to Tarek](https://github.com/Abdelrhman-Ameen/FinVision/issues?q=is%3Aissue+is%3Aopen+assignee%3Atarek0026+label%3A%22mvp%3A+finvision%22) · [Working branch](https://github.com/Abdelrhman-Ameen/FinVision/tree/team/tarek-ml)

~~~bash
git switch --track origin/team/tarek-ml
~~~

| Task | Issue | Effort | Required handoff |
| --- | --- | ---: | --- |
| **TM-01** | [#18](https://github.com/Abdelrhman-Ameen/FinVision/issues/18) Audit the one-year ML baseline and freeze the serving schema | 1.5 d | — |
| **TM-02** | [#21](https://github.com/Abdelrhman-Ameen/FinVision/issues/21) Compare model performance and test input availability | 2.5 d | — |
| **TM-03** | [#24](https://github.com/Abdelrhman-Ameen/FinVision/issues/24) Package a versioned research inference adapter | 2.5 d | — |
| **TM-04** | [#27](https://github.com/Abdelrhman-Ameen/FinVision/issues/27) Connect research inference to the FastAPI app | 2 d | [AB-01 · #16](https://github.com/Abdelrhman-Ameen/FinVision/issues/16) |
| **TM-05** | [#30](https://github.com/Abdelrhman-Ameen/FinVision/issues/30) Sign off model claims, failure behavior and reproducibility | 1.5 d | — |

</details>

## Shared release check

[QA-01 · #31](https://github.com/Abdelrhman-Ameen/FinVision/issues/31) is an unassigned team review of the [requirements matrix](docs/requirements.md). Each owner contributes evidence for their area. Start the review early and complete it before release acceptance.

## Ship in small steps

- Work from your branch and open a PR against `main` for a finished slice. Link the issue with `Closes #<number>` when all its checks pass. Ask one teammate to review the change and include test evidence.
- Keep contract edits small and reviewed across affected lanes. Merge main into your branch before your next task. Use the snapshots in the architecture guide when reviewing earlier experiments.
- Rehearse the sample locally without provider keys. Use synthetic data in commits, design tools and demo material. Store keys in the local server environment.
