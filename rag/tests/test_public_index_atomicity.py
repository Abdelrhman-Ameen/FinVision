from contextlib import closing
import json
import sqlite3

import numpy as np
import pytest

from rag import retrieval
from rag.embeddings import EMBEDDING_SIZE


def test_failed_public_rebuild_keeps_complete_previous_generation(tmp_path, monkeypatch):
    state = {"version": "one", "broken": False}

    def build(database):
        record = {"id": "same", "document_id": "same", "origin": "curated",
                  "title": "unchanged title", "text": state["version"], "terms": []}
        with closing(sqlite3.connect(database)) as db, db:
            db.execute("CREATE TABLE evidence (id TEXT, document_id TEXT, payload TEXT)")
            db.execute("INSERT INTO evidence VALUES ('same', 'same', ?)", (json.dumps(record),))

    class Encoder:
        def __init__(self, _):
            pass

        def encode(self, texts):
            if state["broken"]:
                raise RuntimeError("simulated interrupted rebuild")
            result = np.zeros((len(texts), EMBEDDING_SIZE), dtype=np.float32)
            result[:, 0 if state["version"] == "one" else 1] = 1
            return result

    monkeypatch.setattr(retrieval, "corpus_revision", lambda: state["version"])
    monkeypatch.setattr(retrieval, "download_model", lambda _: None)
    monkeypatch.setattr(retrieval.rag_library, "build_index", build)
    monkeypatch.setattr(retrieval, "LocalEmbeddings", Encoder)
    assert not retrieval.prepare(tmp_path)["cached"]
    assert retrieval.prepare(tmp_path)["cached"]
    first = retrieval.HybridRetriever(tmp_path)
    state.update(version="two", broken=True)
    with pytest.raises(RuntimeError, match="interrupted"):
        retrieval.prepare(tmp_path)
    reopened = retrieval.HybridRetriever(tmp_path)
    assert reopened.database == first.database
    assert reopened.by_id["same"]["text"] == "one" and reopened.vectors[0, 0] == 1
    assert len(list((tmp_path / "public-indexes").iterdir())) == 1
    state["broken"] = False
    assert retrieval.prepare(tmp_path)["reused_embeddings"] == 0
    new = retrieval.HybridRetriever(tmp_path)
    assert new.by_id["same"]["text"] == "two" and new.vectors[0, 1] == 1
    assert retrieval.semantic_records(first.database)[1][0]["text"] == "one"
