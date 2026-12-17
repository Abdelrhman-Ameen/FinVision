# Local statement importer

Use this reviewer to produce a private company JSON from XLSX or CSV. See the [company profile guide](../../docs/company-profile.md) for the data flow, proposed dashboard fields, three worked examples and FinChat API. The dashboard is still planned.

## Run locally

From the repository root, use a Python 3.12 environment.

```powershell
python -m pip install -r src/financial_import/requirements.txt
python -m uvicorn src.financial_import.app:app --host 127.0.0.1 --port 8167 --no-access-log
```

1. Open [the reviewer](http://127.0.0.1:8167/) and select [one synthetic workbook](../../data/financial-examples/). Start with Company A Financials. Upload separate statements together only when they belong to one company.
2. Check the company, reporting dates, basis, currency, unit multiplier and mappings. Supply EGP and units for missing entries in these examples only. Enter unambiguous ISO dates. A unique known name can be preselected. Review similarity suggestions manually. Similarity is a ranking score.
3. Confirm net property and equipment represents all fixed assets only when verified. The three synthetic profiles use this assumption. Otherwise X28 and X64 require a separate fixed assets value. Leave unfamiliar lines unmapped to preserve them for review.
4. Confirm and download the full JSON. The optional CSV contains a statement summary with 13 legacy indicators. Reconfirm after editing. Keep exports private, including notes, invoice data and source names.

For optional offline multilingual E5 suggestions, install `src/financial_import/requirements-embeddings.txt` with pip and run `python -m rag prepare` before starting. The [FinChat setup](../../HOW_TO_RUN.md) downloads pinned weights and prepares its public index. Without local weights the importer uses aliases and text similarity. The importer never requests online embeddings.

## Data contract and limits

- POST raw bytes to `/api/financial-statements/prepare?format=xlsx&filename=example.xlsx`. CSV also accepts `separator=comma`, `semicolon` or `tab`. The reviewer detects periods in rows, periods in columns or long item/value records. It checks the first 40 rows for a header and recognizes one statement table per sheet. At least one readable statement is required per file.
- POST `analysis` (the preparation result with the reviewed company), `mappings` keyed by item ID, `periods` keyed by period ID, `reviewed: true` and the optional boolean `ppe_is_all_fixed_assets` to `/api/financial-statements/confirm-workbook`. See [the synthetic review helper](../../tests/profile_cases.py). Read the returned `profile` for all downstream consumers. The response also contains `dataframe`, `model` for mapping status and `ratio_definitions`.
- One company per batch. The UI accepts up to eight files, 2 MiB each. Limits per workbook include 8 visible sheets, 400 rows by 128 columns per sheet, 400,000 text characters and 512 distinct financial labels. Combined review JSON is limited to 8 MiB. FinChat evidence accepts up to 16 MiB. Split oversized inputs. Hidden sheets, formatting, macros and formula expressions are outside the JSON. Formula results come from caches and may be stale. Recalculate and save in Excel first. Missing caches and errors retain their status.
- Amounts are decimal strings. Units, thousands and millions scale independently. Supported currencies are EGP, USD, EUR, GBP, SAR and AED. No FX conversion is inferred. Accounting checks run when the relevant totals exist. Review date conflicts, mismatches, unmapped labels and missing inputs. Unknown layouts remain source rows in accepted workbooks.
- The local server reads files in memory and trusts user-reviewed payloads. Use synthetic data. A production service would need authentication, authorization, source integrity checks, retention controls and a deployment review.

## Research boundary

The 13 summary indicators overlap only six of the 12 basic inputs. The [tier snapshot](tiers.json) records ordered names and IDs from the [provisional ML manifest](https://github.com/Abdelrhman-Ameen/FinVision/blob/5aa0c0703fd3edec59060fa9defb8b8df5226815/ML/Reports/feature_availability/approved_feature_sets.json). Models 2–5 take 12, 25, 40 and 52 features. Model 1 is a comparison baseline. Use the paired `columns` and `vector` arrays only when present. No sample-specific scaling or imputation is performed.

[UCI Polish Companies Bankruptcy](https://archive.ics.uci.edu/dataset/365/polish+companies+bankruptcy+data) defines the indicators. The [projection code](projections.py) reports a value or a diagnostic for every X1–X64. X21 and X24 need history and remain unavailable. X29 uses base 10 as a research assumption. X55 is an amount. X43 combines receivable days and inventory days. X48 and X49 require explicit EBITDA. Confirm label definitions, cost conventions and original training units before interpreting derived values. Forecasts, nonannual or conflicting data, failed checks and missing features cannot yield a complete research vector.

The app never serves a bankruptcy prediction. Matching the saved model's interface does not establish that its training currency, population or calibration transfers to Egyptian companies.

## Verify

```powershell
python -m pip install -r src/financial_import/requirements-test.txt
python -m pytest tests -q
```

For the additional integration checks, fetch the reference tag and build the local index once. No generator or provider key is needed.

```powershell
git fetch origin tag reference/ml-baseline
python -m pip install -r rag/requirements-dev.txt lightgbm==4.6.0
python -m rag prepare
$env:FINVISION_INTEGRATION = "1"
python -m pytest tests rag/tests -q
```

The 12 synthetic workbooks cover A, B and C and alternative exports. The tests compare annual inputs with independent reference calculations, then run the native LightGBM text extracted from hash-checked artifacts. A separate complete synthetic case checks all four model interfaces. Tests also exercise the local retriever, private payroll lookup, unmapped items and isolation from web search. No Python pickle is executed.

The reviewer, original tests and examples were adapted from the team's earlier financial-excel-import work at `123a49885ae7d9e083c85e64e1370fc744010991`.
