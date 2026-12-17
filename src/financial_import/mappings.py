"""Local bilingual suggestions for uploaded financial line-item labels."""

from __future__ import annotations

from difflib import SequenceMatcher
from functools import lru_cache
import re
import unicodedata

from .statements import FIELDS


MODEL_ID = "intfloat/multilingual-e5-small"

_DESCRIPTIONS = {
    "net_profit": "profit after tax or net earnings for the reporting period صافي الربح بعد الضريبة",
    "sales": "sales revenue or operating revenue for the period إيرادات المبيعات",
    "total_sales": "aggregate or total sales revenue إجمالي المبيعات",
    "total_assets": "all assets owned or controlled by the company إجمالي الأصول",
    "total_liabilities": "all liabilities and obligations owed by the company إجمالي الالتزامات",
    "current_assets": "short term assets expected to be realized within a year الأصول المتداولة",
    "short_term_liabilities": "current liabilities and obligations due within twelve months الالتزامات قصيرة الأجل",
    "ebit": "earnings before interest and taxes operating profit EBIT الربح قبل الفوائد والضرائب",
    "equity": "shareholders equity owners funds or net assets حقوق الملكية",
    "inventory": "inventory stock on hand or closing goods المخزون",
    "receivables": "trade accounts receivable amounts due from customers المدينون",
    "total_costs": "total costs and expenses إجمالي التكاليف",
    "cash_balance": "cash and cash equivalents closing cash balance النقد وما يعادله",
}


def normalize_label(value: object) -> str:
    text = unicodedata.normalize("NFKC", str(value or "")).casefold()
    text = text.replace("ـ", "")
    text = re.sub(r"[\u064b-\u065f\u0670]", "", text)
    text = re.sub(r"[أإآٱ]", "ا", text)
    text = re.sub(r"[^\w\s]", " ", text, flags=re.UNICODE)
    return " ".join(text.replace("_", " ").split())


_ALIAS_TO_FIELDS: dict[str, list[str]] = {}
for _field, _spec in FIELDS.items():
    for _alias in (_field, _spec.label, *_spec.aliases):
        _ALIAS_TO_FIELDS.setdefault(normalize_label(_alias), []).append(_field)


@lru_cache(maxsize=1)
def _embedding_model():
    try:
        from rag.embeddings import FILES, LocalEmbeddings, sha256
        from rag.settings import DEFAULT_CACHE

        path = DEFAULT_CACHE / "model"
        if all((path / name).is_file() and sha256(path / name) == digest
               for name, (_, digest) in FILES.items()):
            return LocalEmbeddings(path)
        return None
    except Exception:
        # Keep imports and spreadsheet analysis usable without optional model weights.
        return None


@lru_cache(maxsize=1)
def _passage_vectors():
    import numpy as np

    model = _embedding_model()
    passages = [
        _DESCRIPTIONS.get(field, FIELDS[field].label) + " " + " ".join(FIELDS[field].aliases)
        for field in FIELDS
    ]
    vectors = model.encode(passages)
    return np.asarray(vectors)


def model_status() -> dict:
    try:
        if _embedding_model() is None:
            raise RuntimeError("embedding model unavailable")
    except Exception:
        return {"id": MODEL_ID, "available": False, "method": "alias_and_text_similarity"}
    return {"id": MODEL_ID, "available": True, "method": "multilingual_e5_small"}


def suggest_mappings(labels: list[str], limit: int = 3) -> tuple[dict[str, list[dict]], dict]:
    """Suggest fields without confirming or applying any mapping."""
    unique = list(dict.fromkeys(label.strip() for label in labels if label.strip()))
    model = None
    passages = None
    model_error = False
    try:
        model = _embedding_model()
        if model is None:
            raise RuntimeError("embedding model unavailable")
        passages = _passage_vectors()
        import numpy as np

        pending = [label for label in unique if len(set(_ALIAS_TO_FIELDS.get(normalize_label(label), []))) != 1]
        similarities = {}
        for start in range(0, len(pending), 32):
            batch = pending[start:start+32]
            queries = model.encode([label[:256] for label in batch], query=True)
            similarities.update(zip(batch, np.asarray(queries) @ passages.T))
    except Exception:
        model_error = True
        similarities = None

    field_names = list(FIELDS)
    suggestions = {}
    for label in unique:
        normalized = normalize_label(label)
        exact = list(dict.fromkeys(_ALIAS_TO_FIELDS.get(normalized, [])))
        if len(exact) == 1:
            suggestions[label] = [{"field":exact[0],"score":1.0,"method":"exact_alias"}]
            continue
        if similarities is not None:
            scores = [float(value) for value in similarities[label]]
            ranking = sorted(range(len(field_names)), key=lambda index: scores[index], reverse=True)
            ranked = [(field_names[index], scores[index]) for index in ranking]
        else:
            normalized = normalized[:256]
            ranked = sorted(
                (
                    (
                        field,
                        max(
                            SequenceMatcher(None, normalized, normalize_label(alias)).ratio()
                            for alias in (field, FIELDS[field].label, *FIELDS[field].aliases)
                        ),
                    )
                    for field in field_names
                ),
                key=lambda pair: pair[1],
                reverse=True,
            )

        result = []
        for field in exact:
            result.append({"field": field, "score": 1.0, "method": "exact_alias"})
        for field, score in ranked:
            if field in exact or len(result) >= limit:
                continue
            result.append({"field": field, "score": round(score, 4), "method": "embedding" if similarities is not None else "text_similarity"})
        suggestions[label] = result[:limit]

    status = {
        "id": MODEL_ID,
        "available": not model_error,
        "method": "multilingual_e5_small" if not model_error else "alias_and_text_similarity",
    }
    return suggestions, status
