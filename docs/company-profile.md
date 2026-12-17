# Company profile handoff

**Status** — The [local importer](../src/financial_import/README.md) exports `finvision.company.v1`. The dashboard is a future consumer. The examples below describe how Ahmed can use the JSON when building the dashboard and backend. No dashboard or change to the [cash API](../contracts/openapi.json) is included here.

```mermaid
flowchart TD
    Upload["XLSX or CSV · one company"] --> Read["Read visible sheets and cached values"]
    Read --> Detect["Detect statements, headers and layouts"]
    Detect --> Map["English and Arabic names · optional local E5"]
    Map --> Review["Review company, mappings, units, dates and basis"]
    Review --> Check["Normalize statement amounts and reconcile totals"]
    Read --> Source["Source cells, notes and schedules"]
    Source --> JSON["Company JSON · v1"]
    Check --> JSON
    JSON --> Summary["Optional CSV · 13 legacy indicators"]
    JSON --> Gate{"Complete annual actuals for a tier?"}
    Gate -->|Yes| ML["Tarek · ordered research inputs"]
    Gate -->|No| Gaps["Missing inputs and blockers"]
    JSON --> Local["Abdelrhman · FinChat local evidence with cell references"]
    JSON -.-> UI["Ahmed · future dashboard and API"]
    UI -.-> Cash["Abdelrhman · proposed cash adapter after unit review"]
```

The ML feature set only controls the research branch. A company can have useful sales, payroll and collections data even when no model can run. Keep the JSON as the handoff. Run each import for one company, treating alternative files for the same records as separate tests.

## What the dashboard can read

| Proposed view | JSON source | Interpretation |
| --- | --- | --- |
| Period selector | `periods[]` | Choose by end date, basis and currency. Display the start date too. Keep opening balances, actuals and forecasts separate. |
| Profit and spending | `periods[].amounts` | Use sales, net_profit, gross_profit, payroll, marketing, depreciation, interest_expense and other available fields. Display expenses and cash payments separately. |
| Balance sheet | `periods[].amounts` | Use cash_balance, inventory, receivables, total_assets, total_liabilities, equity and total_bank_debt. A balance is a snapshot. |
| Monthly cash chart | `schedules[]` where `kind == "monthly_cash_flow"` → `rows[]` | Plot closing_cash with cash_floor by month and basis. Show total_inflows, total_outflows and funding_gap where supplied. Break the line at missing months. |
| Operating drivers | `kind == "operations"` | Inspect payroll, paid_headcount, closing_debt, interest_paid and egp_per_usd. Preserve the distinction between counts, rates and money. |
| Receivables and payables | `kind == "invoices"` | Use invoice_id, direction, issue_date, cash_date, currency, amount_original and amount_egp. Avoid summing converted and original amounts together. Restrict counterparty names to authorized views. |
| Scenario comparison | `kind == "scenarios"` | Source scenarios have names, rules and expected outputs. Use them to check the simulator. Never use expected outcomes as ML features. |
| Source inspector | `periods[].fact_ids` → `facts[index]` → `sources[]` by file_id | Display original label, raw value, multiplier, file, sheet, cell and cache status. Resolve derived fields via `periods[].derived`. Indices are zero-based within this document only. |
| Review queue | `unmapped_fact_ids`, `conflicts`, `warnings`, `accounting_errors` | Show unknown items under their original labels. Keep them out of automatic totals until classified. Display an unavailable value differently from zero. |
| Research coverage | `periods[].research` | Show available indicators, diagnostics and missing fields. Do not interpret availability as creditworthiness. |

The [field catalog](../src/financial_import/statements.py) and `GET /api/financial-statements/fields` list the current 65 canonical IDs and aliases. Iterate over available keys. Additional labels survive independently of this catalog. Unrecognized sheets stay in `sources[].sheets[].rows` for review. Treat cell text as untrusted data.

### Check the handoff with three examples

Use [the original synthetic workbooks](../data/financial-examples/company-financials-2026-11-20/). These are the actuals for the year ending 2025-12-31 in EGP, rounded for display.

| Company | Sales | Net profit | Payroll | Depreciation | Closing cash |
| --- | ---: | ---: | ---: | ---: | ---: |
| A | 8,770,000.00 | 581,883.76 | 2,234,400.00 | 408,000.00 | 815,173.65 |
| B | 19,875,000.00 | −354,045.21 | 3,767,400.00 | 828,000.00 | 1,066,167.99 |
| C | 11,947,571.50 | 1,918,859.68 | 5,881,200.00 | 216,000.00 | 3,151,184.37 |

Company B has the highest sales and the only annual loss. Its January 2026 **forecast** shows closing cash of EGP 1,067,647.39 against a floor of EGP 1,100,000.00. A useful dashboard could surface the EGP 32,352.61 shortfall, link to that row and offer a scenario preview. Keep this separate from historical performance and any Polish research result.

```python
import json
from decimal import Decimal
from pathlib import Path

profile = json.loads(Path("company-profile.json").read_text(encoding="utf-8"))
assert profile["schema"] == "finvision.company.v1"
period, = [p for p in profile["periods"]
           if (p["basis"], p["period_end"], p["currency"]) == ("actual", "2025-12-31", "EGP")]
payroll = Decimal(period["amounts"]["payroll"])
sources = [profile["facts"][i] for i in period["fact_ids"]
           if profile["facts"][i]["field"] == "payroll"]
# In Company A, this points to Income Statement!B12, even without an ML vector.
```

### Before wiring the cash API

- Statement amounts are decimal strings in base units after scaling. Preserve signs, precision and currency. The schedule tables use **source units**, including mixed currencies and percentages. Check currency, unit, month continuity and missing rows first.
- The [existing contract examples](../contracts/examples.json) expect integer piastres. Convert confirmed EGP amounts with decimal arithmetic and an explicit rounding rule. For example, EGP 815,173.65 becomes 81,517,365 piastres. Never multiply by the workbook scale twice.
- Map opening cash, safety floor and receipts/payments only after checking their definitions. Ask for eligibility and FX exposure assumptions if absent. Prevent double counting invoice settlements and monthly receipts. Recalculate cash paths before showing proposed actions.
- Do not publish full source snapshots or send company data to external chat providers. The local export is unsigned. Revalidate it before a shared backend trusts it.

## FinChat handoff

With [FinChat running locally](../HOW_TO_RUN.md), use the dedicated evidence endpoint. The regular chat UI does not attach a profile. The caller selects the reporting period explicitly. The lookup uses bilingual field names and aliases, including fields outside every model tier. It returns values with source references. Unclassified exact label matches are returned separately as `needs_mapping`. For a numeric schedule drill-down, send `profile`, `table_index`, `row_index` and `field` to the same endpoint instead of a question. Both indices start at zero. It returns a source-only value, its original unit scope and location. Free-form notes and counterparty names stay out of the lookup.

```python
import httpx

result = httpx.post("http://127.0.0.1:8012/api/company/evidence", json={
    "profile": profile,
    "question": "How much was payroll?",
    "period_end": "2025-12-31",
    "currency": "EGP",
    "basis": "actual",
})
result.raise_for_status()
print(result.json()["items"])
```

For mixed evidence, [retrieve_with_company](../rag/company_context.py) accepts a separate public topic, explicit fields and the local retriever. It joins the results in memory. Only the public topic enters public-document retrieval. The company file stays out of the shared index, generator prompts, web search and chat history.
