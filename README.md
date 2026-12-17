# FinVision

FinVision is a dashboard for founders in Egypt to compare cash scenarios, see where cash drops below a safety floor, and try actions supported by their numbers. A separate research tab evaluates historical Polish company records. Optional FinChat evidence adds dated public context.

## Start here

1. Install Git and access your GitHub account. All three contributors use Python 3.12. Ahmed also uses Node.js 22 and Google Stitch for the complete product.
2. Clone this repository and switch to your branch below. Open your first issue and read the shared examples.

~~~bash
git clone https://github.com/Abdelrhman-Ameen/FinVision.git
cd FinVision
~~~

Run FinChat or the [local XLSX/CSV importer](src/financial_import/README.md) independently. The [company JSON guide](docs/company-profile.md) shows how future dashboard screens can read the same data as FinChat and the research pipeline. The dashboard and its API are still planned.

[Architecture and scope](docs/architecture.md) · [Requirements](docs/requirements.md) · [Shared data](data/README.md) · [API contract](contracts/openapi.json) · [Synthetic examples](contracts/examples.json)

## FinChat and datasets

FinChat answers business questions using the project's public knowledge base and cites its sources. It runs as a standalone local app. Connecting it to the dashboard is a separate task.

| I want to | Go to |
| --- | --- |
| Run or test FinChat | [Setup and test commands](HOW_TO_RUN.md) · [FinChat guide](rag/README.md) |
| Follow a request or check its sources | [Chat request diagram](docs/diagrams/rag-chat-request.md) · [Knowledge base](data/knowledge_base/README.md) |
| Explore financial data | [Poland bankruptcy data](data/poland/README.md) · [Egypt and regional World Bank indicators](data/world-bank/README.md) |
| Review earlier work | [Model comparisons and question sets](reports/rag_model_comparison/) · [Phase 1 project board](https://github.com/users/Abdelrhman-Ameen/projects/1) |

## Stages

1. [Parallel starters](https://github.com/Abdelrhman-Ameen/FinVision/milestone/2). Start full-product Stitch design, cash simulation and the ML audit in parallel using the shared examples.
2. [Working components](https://github.com/Abdelrhman-Ameen/FinVision/milestone/3). Build the frontend and backend, verify financial actions and package the research model independently.
3. [Integration and demo](https://github.com/Abdelrhman-Ameen/FinVision/milestone/4). Integrate the libraries, test the complete app and review release evidence.

## System architecture and owners

Ahmed owns **all Google Stitch designs, the entire frontend and the entire backend**. Abdelrhman supplies the financial logic and FinChat evidence. Tarek supplies the model and its evaluation.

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

Solid arrows show application calls and results. Dotted arrows show supporting data. [Screen inventory and handoffs](docs/architecture.md#product-wide-stitch-design)

## UGRF experiment

**Which invoice protects payroll?** A synthetic February closes at EGP 370,000 even when its balance falls to EGP 170,000 on payday. [Try Tarek's one-invoice stress test](docs/payroll-stress-test.md) and see why collecting from the largest customer can still leave a gap. The offline research prototype runs separately from the monthly MVP.

## Parallel work and integration

```mermaid
flowchart TD
    S["Shared examples and API contract"] --> H["Ahmed · Stitch for all screens"]
    S --> A["Abdelrhman · Cash and actions"]
    S --> T["Tarek · ML audit and evaluation"]
    H --> F["Ahmed · React and FastAPI"]
    A --> C["Ahmed · Live cash integration"]
    F --> C
    T --> M["Tarek · Inference handoff"]
    M --> E["Ahmed · Integrate and test the app"]
    C --> E
    A --> P["Abdelrhman · FinChat and packaging"]
    P -.->|Optional evidence| E
    M --> G["Tarek · Model decision"]
    E --> D["Abdelrhman · Release rehearsal"]
    P --> D
    G --> D
    S -.-> R["Tarek · Optional UGRF study<br/>Payroll stress test"]
    S --> Q["Shared requirements review"]
    Q --> D
```

## Team workstreams

Start at 01 in your section. Use fixtures for independent work until the required library is available. Estimates are in person-days. The last column lists required cross-team handoffs.

<details>
<summary><strong>Ahmed Abousedira</strong> · Full-product Stitch design, frontend and backend</summary>

[Assigned issues](https://github.com/Abdelrhman-Ameen/FinVision/issues?q=is%3Aissue+is%3Aopen+assignee%3AAhmed-Abosedaira+label%3A%22mvp%3A+finvision%22) · [Working branch](https://github.com/Abdelrhman-Ameen/FinVision/tree/team/ahmed-fullstack) · 11 estimated days

```bash
git switch --track origin/team/ahmed-fullstack
```

| Task | Issue | Effort | Required handoff |
| --- | --- | ---: | --- |
| **AH-01** | [#17](https://github.com/Abdelrhman-Ameen/FinVision/issues/17) Design every FinVision screen and flow in Google Stitch | 2 d | — |
| **AH-02** | [#16](https://github.com/Abdelrhman-Ameen/FinVision/issues/16) Build the FastAPI backend and all four API routes | 2 d | — |
| **AH-03** | [#20](https://github.com/Abdelrhman-Ameen/FinVision/issues/20) Implement the React app across all MVP screens | 3 d | — |
| **AH-04** | [#26](https://github.com/Abdelrhman-Ameen/FinVision/issues/26) Connect the live cash backend to the frontend | 2 d | [AB-02 · #22](https://github.com/Abdelrhman-Ameen/FinVision/issues/22) |
| **AH-05** | [#29](https://github.com/Abdelrhman-Ameen/FinVision/issues/29) Integrate model and evidence routes and verify the full app | 2 d | [TM-04 · #27](https://github.com/Abdelrhman-Ameen/FinVision/issues/27) |

</details>

<details>
<summary><strong>Abdelrhman Ameen</strong> · Cash simulation, action logic, FinChat and release testing</summary>

[Assigned issues](https://github.com/Abdelrhman-Ameen/FinVision/issues?q=is%3Aissue+is%3Aopen+assignee%3AAbdelrhman-Ameen+label%3A%22mvp%3A+finvision%22) · [Working branch](https://github.com/Abdelrhman-Ameen/FinVision/tree/team/abdelrhman-analytics) · 10 estimated days

```bash
git switch --track origin/team/abdelrhman-analytics
```

| Task | Issue | Effort | Required handoff |
| --- | --- | ---: | --- |
| **AB-01** | [#19](https://github.com/Abdelrhman-Ameen/FinVision/issues/19) Build the standalone monthly cash simulation engine | 2.5 d | — |
| **AB-02** | [#22](https://github.com/Abdelrhman-Ameen/FinVision/issues/22) Generate evidence-backed actions and export the analysis library | 2 d | — |
| **AB-03** | [#23](https://github.com/Abdelrhman-Ameen/FinVision/issues/23) Verify cash scenarios and action recommendations against reference cases | 1.5 d | — |
| **AB-04** | [#25](https://github.com/Abdelrhman-Ameen/FinVision/issues/25) Prepare FinChat evidence and the local build pipeline | 2.5 d | — |
| **AB-05** | [#28](https://github.com/Abdelrhman-Ameen/FinVision/issues/28) Run the release gate and rehearse the founder demo | 1.5 d | [AH-05 · #29](https://github.com/Abdelrhman-Ameen/FinVision/issues/29), [TM-05 · #30](https://github.com/Abdelrhman-Ameen/FinVision/issues/30), [QA-01 · #31](https://github.com/Abdelrhman-Ameen/FinVision/issues/31) |

</details>

<details>
<summary><strong>Tarek Mohamed</strong> · Model development, inference, validation and optional UGRF study</summary>

[MVP issues](https://github.com/Abdelrhman-Ameen/FinVision/issues?q=is%3Aissue+is%3Aopen+assignee%3Atarek0026+label%3A%22mvp%3A+finvision%22) · [Working branch](https://github.com/Abdelrhman-Ameen/FinVision/tree/team/tarek-ml) · 10 MVP days + 4.5 optional research days

```bash
git switch --track origin/team/tarek-ml
```

| Task | Issue | Effort | Required handoff |
| --- | --- | ---: | --- |
| **TM-01** | [#18](https://github.com/Abdelrhman-Ameen/FinVision/issues/18) Audit the one-year ML baseline and freeze the serving schema | 1.5 d | — |
| **TM-02** | [#21](https://github.com/Abdelrhman-Ameen/FinVision/issues/21) Compare model performance and test input availability | 2.5 d | — |
| **TM-03** | [#24](https://github.com/Abdelrhman-Ameen/FinVision/issues/24) Package a versioned research inference adapter | 2.5 d | — |
| **TM-04** | [#27](https://github.com/Abdelrhman-Ameen/FinVision/issues/27) Validate the inference library and deliver benchmark samples | 2 d | — |
| **TM-05** | [#30](https://github.com/Abdelrhman-Ameen/FinVision/issues/30) Sign off model claims, failure behavior and reproducibility | 1.5 d | — |

**[UGRF milestone](https://github.com/Abdelrhman-Ameen/FinVision/milestone/5)** · Follow TM-06 through TM-08 in order after the MVP tasks, or start from the [research starter](https://github.com/Abdelrhman-Ameen/FinVision/tree/reference/payroll-stress-test/research/payroll) independently. No MVP task waits for this experiment.

| Task | Issue | Effort | Required handoff |
| --- | --- | ---: | --- |
| **TM-06** | [#32](https://github.com/Abdelrhman-Ameen/FinVision/issues/32) Define the payroll stress ledger and reconcile it to the monthly baseline | 1 d | — |
| **TM-07** | [#33](https://github.com/Abdelrhman-Ameen/FinVision/issues/33) Find the smallest single collection that protects every payment date | 2 d | — |
| **TM-08** | [#34](https://github.com/Abdelrhman-Ameen/FinVision/issues/34) Challenge the payroll decision with independent replay and a live demonstration | 1.5 d | — |

</details>

## Shared release check

[QA-01 · #31](https://github.com/Abdelrhman-Ameen/FinVision/issues/31) is an unassigned team review of the [requirements matrix](docs/requirements.md). Each owner contributes evidence for their area. Start the review early and complete it before release acceptance.

## Ship in small steps

- Work from your branch and open a PR against `main` for a finished slice. Link the issue with `Closes #<number>` when all its checks pass. Ask one teammate to review the change and include test evidence.
- Keep contract edits small and reviewed across affected lanes. Merge main into your branch before your next task. Use the snapshots in the architecture guide when reviewing earlier experiments.
- Rehearse the sample locally without provider keys. Use synthetic data in commits, design tools and demo material. Store keys in the local server environment.
