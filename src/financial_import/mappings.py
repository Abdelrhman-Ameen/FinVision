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
        from sentence_transformers import SentenceTransformer

        return SentenceTransformer(MODEL_ID)
    except Exception:
        # Keep imports and spreadsheet analysis usable without optional model weights.
        return None


@lru_cache(maxsize=1)
def _passage_vectors():
    import numpy as np

    model = _embedding_model()
    passages = [
        "passage: " + _DESCRIPTIONS[field] + " " + " ".join(FIELDS[field].aliases)
        for field in FIELDS
    ]
    vectors = model.encode(passages, normalize_embeddings=True, convert_to_numpy=True)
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

        queries = model.encode(
            ["query: " + label for label in unique],
            normalize_embeddings=True,
            convert_to_numpy=True,
        )
        similarities = np.asarray(queries) @ passages.T
    except Exception:
        model_error = True
        similarities = None

    field_names = list(FIELDS)
    suggestions = {}
    for row, label in enumerate(unique):
        normalized = normalize_label(label)
        exact = list(dict.fromkeys(_ALIAS_TO_FIELDS.get(normalized, [])))
        if similarities is not None:
            scores = [float(value) for value in similarities[row]]
            ranking = sorted(range(len(field_names)), key=lambda index: scores[index], reverse=True)
            ranked = [(field_names[index], scores[index]) for index in ranking]
        else:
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
