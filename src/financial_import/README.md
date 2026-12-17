# Financial statement import

Run from the repository root with Python 3.12.

```powershell
python -m pip install -r src/financial_import/requirements.txt
python -m uvicorn financial_import.app:app --app-dir src
```

Open [the local upload screen](http://127.0.0.1:8000/). You can upload one or more XLSX/CSV files for the same company. Files are read in memory and are not saved by this component. Do not combine different companies in one upload batch.

Run the component tests with:

```powershell
python -m pip install -r src/financial_import/requirements-test.txt
python -m pytest -q tests/test_financial_import.py
```

## Prepare statements

1. Upload the workbook or workbooks. The importer identifies income statements, balance sheets and cash-flow statements and ignores operational schedules such as invoices and monthly cash-flow schedules.
2. The layout detector supports periods in rows, periods in columns, and long tables with one financial line item per row. It finds header rows below title/metadata rows and reads all detected reporting periods.
3. Review every period's start/end date, basis (`actual`, `forecast`, `opening`, etc.), reporting currency and unit multiplier. Undetected currency and unit values are prefilled from the editable defaults (EGP and units); verify them against the source file before confirming. Amounts are normalized to base currency units; no currency conversion is performed.
4. Review each source line item's suggested canonical field. Exact aliases are preselected for convenience, while semantic suggestions always require the user's confirmation. Unmapped or irrelevant lines can be skipped. Duplicate values are never added together; identical duplicates are consolidated and conflicting values are left out with a warning.
5. Confirm to create a pandas DataFrame with one row per company, period end, basis and currency. Its columns include metadata, the canonical financial items, all 13 existing Poland attributes (`Attr1`, `Attr2`, `Attr3`, `Attr4`, `Attr7`, `Attr9`, `Attr10`, `Attr23`, `Attr40`, `Attr46`, `Attr51`, `Attr58`, `Attr63`), and a `missing_inputs` diagnostic. The result can be downloaded as CSV.

When `multilingual-e5-small` is installed and its weights are available, line-item suggestions use it locally with the `query:` and `passage:` prefixes. To enable it, install the optional package:

```powershell
python -m pip install -r src/financial_import/requirements-embeddings.txt
```

The first model use may download weights from Hugging Face. Uploaded workbook contents are not sent to a model API. If the model package or weights are unavailable, the importer keeps exact bilingual aliases and uses local text similarity as a fallback; the user can still choose any field manually.

The amount reader supports decimal points, English or Arabic-Indic digits, Arabic decimal/thousands separators and accounting negatives such as `(120.50)`. Excel formulas use cached workbook values when available. A formula without a cached value is surfaced for review and is not treated as zero.

## Backend contract

| Route | Behavior |
| --- | --- |
| `GET /api/financial-statements/fields` | Canonical field IDs, labels and aliases |
| `GET /api/financial-statements/template.csv` | Empty CSV template |
| `POST /api/financial-statements/preview?format=xlsx` | Existing low-level preview for visible sheets |
| `POST /api/financial-statements/prepare?format=xlsx&filename=...` | Detect statements/layouts/periods and return reviewable mappings |
| `POST /api/financial-statements/confirm-workbook` | Apply the reviewed mapping and metadata, calculate ratios and return `{columns, data}` for the DataFrame |
| `POST /api/financial-statements/confirm` | Existing single-statement confirmation route, retained for compatibility |

Each `Attr*` column uses the current formula in `statements.py`. A ratio with missing inputs is `null`; `missing_inputs` lists the canonical fields needed for that ratio. A zero denominator is reported separately from missing data. The existing source-field set and all 13 ratio definitions remain the interface for the downstream multi-tier model; selecting its 5/8/13-field input tier is outside this import component.

Python components can use `normalize_workbook_dataframe(reviewed_payload)` from `financial_import.preparation` to receive the pandas DataFrame directly after the same review payload has been confirmed.

Each file is limited to 2 MiB, 8 visible sheets and 400 rows by 32 columns per sheet. The preview text is bounded. Before publishing, put the endpoints behind the app's authentication and use HTTPS.

## Sample workbooks

The [financial examples](../../data/financial-examples/) contain synthetic statements for Companies A, B and C, simplified workbooks, and six alternate layouts. They are intended for development and import tests.

Bankruptcy scoring and scenario simulation are separate integration work.
