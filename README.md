# FinVision

Egyptian Startup Intelligence System

FinVision helps founders in Egypt ask questions about their business and review financial data. The project combines a chatbot that cites its sources with a machine-learning component for financial analysis.

## Project data

- [Poland bankruptcy data](data/poland/README.md) for training and evaluating the ML models.
- [World Bank indicators](data/world-bank/README.md) for economic analysis in Egypt and comparator economies.

The [data guide](data/README.md) links to the files, sources, and formats.

## Architecture

This diagram shows the target system design.

```mermaid
flowchart TD
    INPUT["Startup Profile + Query<br/>(User Input)"] --> ROUTER["AI Orchestrator / Intent Router"]
    FILES["Financial Statements (Excel / CSV)"] --> IMPORT["Import, Validate and Normalize"]

    ROUTER --> RAG["RAG<br/>Market Evidence"]
    ROUTER --> SIM["Cash-flow Simulation"]
    ROUTER --> ML["Financial Distress<br/>Model + SHAP"]
    IMPORT -.-> SIM
    IMPORT -.-> ML

    subgraph SUPPORT[Supporting Data / Context]
        KB["Knowledge Base<br/>+ Public Web Fallback"]
        ECON["Egyptian Economic Context"]
    end
    KB -.-> RAG
    ECON -.-> RAG
    ECON -.->|Scenario assumptions| SIM

    RAG --> RESULT["Result Fusion + LLM Response"]
    SIM --> RESULT
    ML --> RESULT
    RESULT --> UI["Dashboard + Chat"]
    style SUPPORT fill:transparent,stroke:#94a3b8,stroke-dasharray:5 5
```

Solid arrows show request and result paths. Dotted arrows show data inputs. The router can combine paths when a question needs more than one tool. SHAP explains model scores. The simulation shows its assumptions and the cash-flow changes they produce.

Track Phase 1 work on the [FinVision project board](https://github.com/users/Abdelrhman-Ameen/projects/1).
