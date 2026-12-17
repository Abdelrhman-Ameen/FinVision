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

[Architecture and scope](docs/architecture.md) · [Shared data](data/README.md) · [API contract](contracts/openapi.json) · [Synthetic examples](contracts/examples.json)

## Stages

1. [Parallel starters](https://github.com/Abdelrhman-Ameen/FinVision/milestone/2). Freeze the shared API and example. Start the API, dashboard design, and ML audit in parallel.
2. [Working components](https://github.com/Abdelrhman-Ameen/FinVision/milestone/3). Run cash accounting, dashboard fixtures and ML evaluation independently. Each lane demonstrates its component and handles invalid or unavailable inputs.
3. [Integration and demo](https://github.com/Abdelrhman-Ameen/FinVision/milestone/4). Connect the real paths, verify a fresh checkout, review the model gate and rehearse the founder scenario.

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
    E --> D["Fresh-checkout demo"]
    M --> D
    P --> D
~~~

## Team workstreams

Each lane has five issues and roughly 10 person-days of work. These are estimates for comparing workload, with no calendar deadlines implied. Work top to bottom within your lane. A native **Blocked by** link marks a required handoff from another owner. Build against the synthetic fixtures while the real component is in progress.

<details>
<summary><strong>Abdelrhman Ameen</strong> · Backend, cash engine and delivery</summary>

GitHub owner [Abdelrhman-Ameen](https://github.com/Abdelrhman-Ameen) · [Working branch](https://github.com/Abdelrhman-Ameen/FinVision/tree/team/abdelrhman-backend)

~~~bash
git switch --track origin/team/abdelrhman-backend
~~~

| Order | Issue | Effort | Required handoff |
| --- | --- | ---: | --- |
| 1 | [FV-01 · #16](https://github.com/Abdelrhman-Ameen/FinVision/issues/16) Start the FastAPI service and enforce the shared contract | 1.5 d | — |
| 2 | [FV-04 · #19](https://github.com/Abdelrhman-Ameen/FinVision/issues/19) Implement deterministic monthly cash-flow analysis | 2.5 d | — |
| 3 | [FV-07 · #22](https://github.com/Abdelrhman-Ameen/FinVision/issues/22) Generate traceable action suggestions from cash results | 2.5 d | — |
| 4 | [FV-10 · #25](https://github.com/Abdelrhman-Ameen/FinVision/issues/25) Package the local app and isolate the optional FinChat adapter | 2 d | — |
| 5 | [FV-13 · #28](https://github.com/Abdelrhman-Ameen/FinVision/issues/28) Run the release gate and rehearse the founder demo | 1.5 d | [FV-14 · #29](https://github.com/Abdelrhman-Ameen/FinVision/issues/29), [FV-15 · #30](https://github.com/Abdelrhman-Ameen/FinVision/issues/30) |

</details>

<details>
<summary><strong>Ahmed Abosdera</strong> · Stitch, dashboard and browser integration</summary>

GitHub owner [Ahmed-Abosedaira](https://github.com/Ahmed-Abosedaira) · [Working branch](https://github.com/Abdelrhman-Ameen/FinVision/tree/team/ahmed-dashboard)

~~~bash
git switch --track origin/team/ahmed-dashboard
~~~

| Order | Issue | Effort | Required handoff |
| --- | --- | ---: | --- |
| 1 | [FV-02 · #17](https://github.com/Abdelrhman-Ameen/FinVision/issues/17) Prototype the founder dashboard in Google Stitch | 1.5 d | — |
| 2 | [FV-05 · #20](https://github.com/Abdelrhman-Ameen/FinVision/issues/20) Build scenario inputs and visual cash-flow analysis | 2.5 d | — |
| 3 | [FV-08 · #23](https://github.com/Abdelrhman-Ameen/FinVision/issues/23) Build action cards and a separate research panel | 2.5 d | — |
| 4 | [FV-11 · #26](https://github.com/Abdelrhman-Ameen/FinVision/issues/26) Connect the dashboard to live cash analysis | 2 d | [FV-07 · #22](https://github.com/Abdelrhman-Ameen/FinVision/issues/22) |
| 5 | [FV-14 · #29](https://github.com/Abdelrhman-Ameen/FinVision/issues/29) Verify complete dashboard journeys and accessibility | 1.5 d | [FV-12 · #27](https://github.com/Abdelrhman-Ameen/FinVision/issues/27) |

</details>

<details>
<summary><strong>Tarek Mohamed</strong> · Model evaluation, inference and research safeguards</summary>

GitHub owner [tarek0026](https://github.com/tarek0026) · [Working branch](https://github.com/Abdelrhman-Ameen/FinVision/tree/team/tarek-ml)

~~~bash
git switch --track origin/team/tarek-ml
~~~

| Order | Issue | Effort | Required handoff |
| --- | --- | ---: | --- |
| 1 | [FV-03 · #18](https://github.com/Abdelrhman-Ameen/FinVision/issues/18) Audit the one-year ML baseline and freeze the serving schema | 1.5 d | — |
| 2 | [FV-06 · #21](https://github.com/Abdelrhman-Ameen/FinVision/issues/21) Compare model performance and test input availability | 2.5 d | — |
| 3 | [FV-09 · #24](https://github.com/Abdelrhman-Ameen/FinVision/issues/24) Package a versioned research inference adapter | 2.5 d | — |
| 4 | [FV-12 · #27](https://github.com/Abdelrhman-Ameen/FinVision/issues/27) Connect research inference to the FastAPI app | 2 d | [FV-01 · #16](https://github.com/Abdelrhman-Ameen/FinVision/issues/16) |
| 5 | [FV-15 · #30](https://github.com/Abdelrhman-Ameen/FinVision/issues/30) Sign off model claims, failure behavior and reproducibility | 1.5 d | — |

</details>

## Ship in small steps

- Work from your branch and open a PR against `main` for a finished slice. Link the issue with `Closes #<number>` when all its checks pass. Ask one teammate to review the change and include test evidence.
- Keep contract edits small and reviewed across affected lanes. Merge main into your branch before your next task. Review the existing experiment branches before reusing their code.
- Rehearse the sample locally without provider keys. Use synthetic data in commits, design tools and demo material. Store keys in the local server environment.
