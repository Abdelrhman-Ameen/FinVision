"""Optional offline acceptance run using the exact FinVision research snapshot."""

from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess

import pytest
from fastapi.testclient import TestClient
from rag.company_context import retrieve_with_company
from src.financial_import.app import app
from src.financial_import.mappings import suggest_mappings
from src.financial_import.projections import MANIFEST, TIERS
from profile_cases import SAMPLES, review, reference_vector

pytestmark = pytest.mark.skipif(
    os.environ.get("FINVISION_INTEGRATION") != "1",
    reason="Requires the pinned model commit and prepared local FinChat index",
)
ROOT = Path(__file__).resolve().parents[1]


def artifact(path):
    return subprocess.check_output(
        ["git", "show", MANIFEST["source_commit"] + ":ML/" + path], cwd=ROOT
    )


@pytest.fixture(scope="module")
def boosters():
    import lightgbm as lgb

    manifest = json.loads(
        artifact("Reports/feature_availability/approved_feature_sets.json")
    )
    for n, model in enumerate(manifest["models_2_to_5"].values(), 2):
        assert list(TIERS[str(n)].items()) == list(
            zip(model["uci_ids"], model["features"], strict=True)
        )
    return {
        key: load_booster(lgb, key, digest)
        for key, digest in {
            "2": "adb7b541db1c2e2c44d49087ee398812586ce99b1515474c6ab69a4c090fc0db",
            "3": "f2c86f92ade2e5961792d3497380b351d18707cdf85ac2f622f5947e703a2b24",
            "4": "f999135ed32a0682900e30b8367ba556d2ebc85d7d2eb3bd23f6b43ca391c7e6",
            "5": "dfdf70e57772e9e63df19ae2d5bf7ca9183db95e1339fa1c5e1b153665d76dbd",
        }.items()
    }


def load_booster(lgb, key, digest):
    # Extract only the pinned native LightGBM text. Never unpickle a supplied model.
    data = artifact(f"Models/lightgbm_1year_model_{key}.pkl")
    assert sha256(data).hexdigest() == digest
    pos = data.index(b"tree\nversion=v4")
    assert data[pos - 5 : pos - 4] == b"X"
    size = int.from_bytes(data[pos - 4 : pos], "little")
    model = lgb.Booster(model_str=data[pos : pos + size].decode("utf8"))
    assert model.num_feature() == len(TIERS[key])
    cursor = data.index(b"feature_names_in_")
    for name in TIERS[key].values():
        cursor = data.index(name.encode(), cursor, pos) + len(name)
    return model


@pytest.fixture(scope="module")
def library():
    from rag.retrieval import HybridRetriever

    return HybridRetriever(ROOT / ".local" / "rag")


def test_bilingual_local_embedding():
    values, status = suggest_mappings(["أرباح المنشأة الصافية بعد خصم الضرائب"])
    assert status["available"]
    assert all(v["method"] == "embedding" for v in next(iter(values.values())))


@pytest.mark.parametrize("path", sorted(SAMPLES.rglob("*.xlsx")), ids=lambda p: p.stem)
def test_actual_model_and_local_library(boosters, library, path):
    import numpy as np

    client = TestClient(app)
    url = "/api/financial-statements/"
    prepared = client.post(
        url + "prepare",
        params={"format": "xlsx", "filename": path.name},
        content=path.read_bytes(),
    )
    prepared.raise_for_status()
    res = client.post(url + "confirm-workbook", json=review(prepared.json()))
    res.raise_for_status()
    profile = json.loads(json.dumps(res.json()["profile"], allow_nan=False))
    period = next(p for p in profile["periods"] if p["basis"] == "actual")
    tier = period["research"]["tiers"]["2"]
    assert tier["columns"] == list(TIERS["2"].values())
    batch = np.array(
        [tier["vector"], reference_vector(profile["company"])], dtype=float
    )
    assert np.isfinite(batch).all()
    # No imputation is needed for complete test inputs. Compare to independently
    # calculated features and native predictions without exposing a risk score.
    result = boosters["2"].predict(batch, num_threads=1)
    assert np.isfinite(result).all() and result[0] == pytest.approx(
        result[1], abs=1e-12
    )
    ctx = retrieve_with_company(
        library,
        profile,
        period_end="2025-12-31",
        currency="EGP",
        fields=["net_profit", "sales", "payroll"],
        public_topic="cash flow management for small businesses",
    )
    assert ctx["public"] and all(x["id"] for x in ctx["public"])
    assert ctx["company"]["items"][0]["amount"] == period["amounts"]["net_profit"]
    assert "counterparty" not in json.dumps(ctx["company"])


def test_all_four_research_models_on_complete_synthetic_input(boosters):
    import numpy as np
    from src.financial_import.statements import FIELDS

    # Additional generated case for interface testing only. Do not fill real gaps.
    values = {k: i + 2 for i, k in enumerate(FIELDS)}
    values.update(
        total_assets=1000,
        total_liabilities=400,
        equity=600,
        sales=900,
        total_sales=920,
        operating_cash_flow=120,
        investing_cash_flow=-50,
        financing_cash_flow=-25,
        net_change_in_cash=45,
        opening_cash=100,
        cash_balance=145,
    )
    csv = "Period start,Period end,Basis,Currency,Scale," + ",".join(values) + "\n"
    csv += (
        "2025-01-01,2025-12-31,actual,EGP,1,"
        + ",".join(map(str, values.values()))
        + "\n"
    )
    client = TestClient(app)
    url = "/api/financial-statements/"
    response = client.post(
        url + "prepare?format=csv&filename=income.csv", content=csv.encode()
    )
    response.raise_for_status()
    result = client.post(url + "confirm-workbook", json=review(response.json()))
    result.raise_for_status()
    research = result.json()["profile"]["periods"][0]["research"]
    assert set(research["diagnostics"]) == {"X21", "X24"}
    for key, model in boosters.items():
        tier = research["tiers"][key]
        assert tier["columns"] == list(TIERS[key].values())
        assert np.isfinite(
            model.predict(np.array([tier["vector"]]), num_threads=1)
        ).all()


def test_finchat_local_route_does_not_call_public_search_or_provider(library):
    import httpx
    from unittest.mock import Mock
    from rag.app import create_app
    from rag.settings import Settings
    from profile_cases import load_profile

    def deny(request):
        pytest.fail("Unexpected outbound request")

    library = Mock(database=library.database)
    chat = create_app(
        settings=Settings(), retriever=library, transport=httpx.MockTransport(deny)
    )
    profile = load_profile(next(SAMPLES.rglob("Company_A_Financials.xlsx")))
    data = {
        "question": "كانت الرواتب كام؟",
        "profile": profile,
        "currency": "EGP",
        "period_end": "2025-12-31",
    }
    with TestClient(chat, base_url="http://localhost") as client:
        response = client.post("/api/company/evidence", json=data)
        response.raise_for_status()
        item = response.json()["items"][0]
        assert item["amount"] == "2234400" and item["sources"][0]["cell"]
        assert response.headers["cache-control"] == "no-store"
        schedule = {
            "profile": profile,
            "table_index": 0,
            "row_index": 0,
            "field": "payroll",
        }
        row = client.post("/api/company/evidence", json=schedule).json()
        assert row["value"] == "186200" and row["location"]["month"] == "2025-01-01"
        assert row["status"] == "source_only" and row["unit"] == "source_as_reported"
        blocked = {**schedule, "table_index": 2, "field": "counterparty"}
        assert client.post("/api/company/evidence", json=blocked).status_code == 422
        assert (
            client.post(
                "/api/company/evidence",
                json=data,
                headers={"Origin": "https://example.org"},
            ).status_code
            == 403
        )
        assert (
            client.post(
                "/api/company/evidence", json={**data, "period_end": "2026-12-31"}
            ).status_code
            == 422
        )
    library.search.assert_not_called()


@pytest.mark.parametrize(
    ("question", "expected", "semantic"),
    [
        ("Inflation in Morocco in 2021? Inflation in Egypt in 2020?", ["mar-2021", "egy-2020"], True),
        ("التضخم في مصر سنة 2021؟ التضخم في المغرب سنة 2020؟", ["egy-2021", "mar-2020"], False),
    ],
)
def test_finchat_parallel_observations_use_real_snapshot(library, question, expected, semantic):
    import httpx
    from rag.app import CHAT_EVENTS, create_app
    from rag.settings import Settings

    def deny(request):
        pytest.fail("An annual comparison must stay local")

    application = create_app(
        settings=Settings(semantic_planner=semantic, web_search="exa", provider="ollama", model="gemma3:4b"),
        retriever=library,
        transport=httpx.MockTransport(deny),
    )
    with TestClient(application, base_url="http://localhost") as client:
        response = client.post("/api/chat", json={"question": question}, headers={"Accept": CHAT_EVENTS})
        response.raise_for_status()
        progress, result = map(json.loads, response.iter_lines())
    assert progress == {"type": "search", "source": "knowledge_base"}
    assert result["type"] == "result" and result["http_status"] == 200
    answer = result["data"]
    assert answer["route"] == "historical_indicator" and answer["status"] == "answered"
    assert [source["id"] for source in answer["sources"]] == [
        f"wdi-fp.cpi.totl.zg-{scope}" for scope in expected
    ]
    for index, (block, source) in enumerate(zip(answer["blocks"], answer["sources"], strict=True), 1):
        assert block["citations"] == [index] and source["number"] == index
        assert block["text"] == source["excerpt"]
