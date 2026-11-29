"""Fetch dated World Development Indicators for Egypt and comparator economies."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import date
import gzip
import hashlib
import json
from pathlib import Path
import sys
from urllib.parse import urlencode

from .refresh_rag_publications import OUTPUT, request, write_jsonl


BASE = "https://api.worldbank.org/v2"
COUNTRIES = (
    "EGY", "DZA", "MAR", "TUN", "JOR", "LBN", "IRQ", "SAU", "ARE", "OMN", "QAT", "KWT",
    "BHR", "TUR", "KEN", "NGA", "ZAF", "PAK", "IND", "IDN", "VNM", "BRA", "MEX",
)
CONFIG = OUTPUT.parent / "coverage" / "wdi_indicators.json"
CORE = {"FP.CPI.TOTL.ZG", "PA.NUS.FCRF", "FR.INR.LEND", "NY.GDP.MKTP.KD.ZG"}
CLDR = (
    "https://raw.githubusercontent.com/unicode-org/cldr-json/48.0.0/"
    "cldr-json/cldr-localenames-full/main"
)


def fetch(path: str, **parameters) -> list:
    url = f"{BASE}/{path}?" + urlencode({"format": "json", **parameters}, safe=":")
    data = json.loads(request(url, 5_000_000))
    if not isinstance(data, list) or len(data) != 2 or not isinstance(data[1], list):
        raise ValueError(f"Unexpected World Bank API response for {path}")
    return data


def economy_catalog() -> dict:
    metadata, rows = fetch("country", per_page=400)
    if metadata["pages"] != 1:
        raise ValueError("Incomplete World Bank country catalogue")
    translations = {}
    for language in ("ar", "en"):
        locale = json.loads(request(f"{CLDR}/{language}/territories.json", 100_000))
        translations[language] = locale["main"][language]["localeDisplayNames"]["territories"]
    economies = {
        row["id"]: {"en": translations["en"].get(row["iso2Code"], row["name"]),
                    "ar": translations["ar"].get(row["iso2Code"], row["name"]),
                    "world_bank": row["name"]}
        for row in rows if row["region"]["value"] != "Aggregates"
    }
    if len(economies) < 200 or not set(COUNTRIES) <= economies.keys():
        raise ValueError("Incomplete World Bank economy catalogue")
    return economies


def series(spec: dict, start: int, end: int, *, countries=COUNTRIES) -> tuple[dict, list[dict]]:
    indicator = spec["id"]
    _, definitions = fetch(f"indicator/{indicator}", source=2)
    if not definitions:
        raise ValueError(f"Missing definition for {indicator}")
    definition = definitions[0]
    markets = "all" if len(countries) > 200 else ";".join(countries)
    path = f"country/{markets}/indicator/{indicator}"
    # Keep each page within the shared request byte budget.
    parameters = {"date": f"{start}:{end}", "per_page": 20000}
    metadata, observations = fetch(path, **parameters)
    for page in range(2, metadata["pages"] + 1):
        next_metadata, page_rows = fetch(path, **parameters, page=page)
        if (next_metadata["page"] != page or next_metadata["pages"] != metadata["pages"]
                or next_metadata.get("lastupdated") != metadata.get("lastupdated")):
            raise ValueError(f"Inconsistent pagination for {indicator}")
        observations.extend(page_rows)
    if len(observations) != metadata["total"]:
        raise ValueError(f"Incomplete observations for {indicator}")
    records = []
    for row in observations:
        if row["countryiso3code"] not in countries or row["value"] is None:
            continue
        country = row["countryiso3code"]
        year = int(row["date"])
        records.append({
            "indicator": indicator, "country": country, "year": year, "value": row["value"],
            "status": row.get("obs_status") or None, "unit": spec["unit"],
            "source": f"{BASE}/country/{country}/indicator/{indicator}?format=json&date={year}&source=2",
        })
    records.sort(key=lambda row: (row["country"], row["year"]))
    egypt_years = [row["year"] for row in records if row["country"] == "EGY"]
    details = {
        **spec, "name": definition["name"], "definition": definition.get("sourceNote", ""),
        "source_organization": definition.get("sourceOrganization", ""),
        "last_updated": metadata.get("lastupdated"), "observations": len(records),
        "country_count": len({row["country"] for row in records}),
        "egypt_latest_year": max(egypt_years, default=None),
        "source": f"https://data.worldbank.org/indicator/{indicator}",
    }
    return details, records


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--as-of", type=date.fromisoformat, default=date.today())
    parser.add_argument("--start-year", type=int, default=2010)
    parser.add_argument("--output-dir", type=Path, default=OUTPUT)
    parser.add_argument("--expand-core", action="store_true",
                        help="Expand four core annual series to all economies, preserving other series")
    args = parser.parse_args()
    specifications = json.loads(CONFIG.read_text(encoding="utf-8"))
    metrics, rows, failed = [], [], []
    countries = COUNTRIES
    economies = {}
    if args.expand_core:
        economies = economy_catalog()
        countries = tuple(sorted(economies))
        original = json.loads((OUTPUT / "indicator_snapshot.json").read_text(encoding="utf-8"))
        if original["start_year"] != args.start_year:
            parser.error("--start-year must match the source snapshot when expanding only the core series")
        metrics = [item for item in original["series"] if item["id"] not in CORE]
        with gzip.open(OUTPUT / "annual_observations.jsonl.gz", "rt", encoding="utf-8") as previous:
            rows = [row for line in previous if (row := json.loads(line))["indicator"] not in CORE]
        specifications = [spec for spec in specifications if spec["id"] in CORE]
    with ThreadPoolExecutor(max_workers=7) as pool:
        jobs = [(spec["id"], pool.submit(series, spec, args.start_year, args.as_of.year, countries=countries))
                for spec in specifications]
        for code, job in jobs:
            try:
                definition, records = job.result()
                if not records:
                    raise ValueError("No populated observations in the selected countries and years")
                metrics.append(definition)
                rows.extend(records)
            except (OSError, ValueError, KeyError) as exc:
                failed.append({"indicator": code, "reason": str(exc)})
    if not metrics or (args.expand_core and failed):
        print(json.dumps(failed, indent=2), file=sys.stderr)
        return 1
    output = args.output_dir
    output.mkdir(parents=True, exist_ok=True)
    observation_file = output / "annual_observations.jsonl.gz"
    write_jsonl(observation_file, rows)
    summary = {
        "retrieved_for": args.as_of.isoformat(), "start_year": args.start_year,
        "source": "https://data.worldbank.org/indicator",
        "data_terms": "https://www.worldbank.org/en/about/legal/terms-of-use-for-datasets",
        "countries": list(countries), "observations": len(rows),
        "observations_sha256": hashlib.sha256(observation_file.read_bytes()).hexdigest(),
        "series": metrics, "unavailable": failed,
    }
    if economies:
        summary["economies"] = economies
        summary["economy_catalog_sources"] = [f"{BASE}/country", CLDR]
        summary["unavailable"] += [failure for failure in original["unavailable"] if failure["indicator"] not in CORE]
    (output / "indicator_snapshot.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(f"{len(metrics)} series, {len(rows)} observations, {len(failed)} unavailable series")
    if failed:
        print(json.dumps(failed, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
