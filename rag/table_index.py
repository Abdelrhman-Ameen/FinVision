"""Local multi-vector lookup. The only published content is hash-approved public PDF data."""

from collections import defaultdict
from contextlib import closing
from hashlib import sha256
import json
import sqlite3
from pathlib import Path
from tempfile import NamedTemporaryFile

import numpy as np

from .data_tools.public_tables import Grid, catalog, digest, read_grids
from .data_tools.rag_library import words
from .embeddings import EMBEDDING_SIZE
from .table_cells import AR, cells
from .passage_index import incremental
from .retrieval import active_index, VECTORS, EMBEDDING_SCHEMA

FILE = "public-tables-v1.npz"
VERSION = "public-tables-v1"


def views(grids):
    """One Arabic and one English table description plus row and column search views."""
    sources = catalog()
    for grid in grids:
        publisher = sources[grid.document]["publisher"]
        by_row = {}
        by_col = {}
        for c in cells(grid):
            by_row[c.row] = c.metric
            by_col[c.column] = (c.segment, c.period)
        periods = " ".join(dict.fromkeys(v[1] for v in by_col.values()))
        segments = " ".join(dict.fromkeys(v[0] for v in by_col.values()))
        prefix = f"{publisher} {periods}"
        yield (
            grid.key,
            0,
            0,
            f"{prefix} {grid.heading} {segments} " + ", ".join(dict.fromkeys(by_row.values())),
        )
        aliases = {
            i: AR.get(metric.casefold(), AR.get(metric.split(" %")[0].casefold(), ""))
            for i, metric in by_row.items()
        }
        yield grid.key, 0, 0, f"{prefix} {grid.ar} " + ", ".join(dict.fromkeys(aliases.values()))
        for i, metric in by_row.items():
            yield grid.key, i, 0, f"{publisher} {grid.heading} {metric} {grid.ar} {aliases[i]} {periods}"
        for j, (segment, period) in by_col.items():
            yield (
                grid.key,
                0,
                j,
                f"{publisher} {grid.heading} {grid.ar} {segment} {AR.get(segment.casefold(), '')} {period}",
            )


def version(revision):
    return digest([VERSION, revision, EMBEDDING_SCHEMA, catalog()])


def validate(matrix, keys):
    if matrix.shape != (len(keys), EMBEDDING_SIZE) or not np.allclose(
        np.linalg.norm(matrix, axis=1), 1, atol=0.003
    ):
        raise ValueError("Invalid table embeddings")


def build(cache, encoder=None, *, target=None):
    folder = target or active_index(cache)
    with np.load(folder / VECTORS, allow_pickle=False) as z:
        revision = z["revision"].item()
    grids = list(read_grids(cache / "public-pages"))
    records = list(views(grids))
    matrix, keys = incremental(
        cache,
        active_index(cache) / FILE,
        [v[3] for v in records],
        encoder,
        legacy=lambda data: data["views"].item() == digest(records)
        and data["version"].item() == version(revision),
        batch_size=32,
    )
    validate(matrix, records)
    path = folder / FILE
    with NamedTemporaryFile(dir=folder, delete=False) as out:
        tmp = Path(out.name)
        try:
            np.savez(
                out,
                version=version(revision),
                hashes=keys,
                grids=json.dumps([g.rows for g in grids]),
                vectors=matrix,
                checksum=sha256(matrix.tobytes()).hexdigest(),
                views=digest(records),
            )
            out.close()
            TableIndex(folder, revision, source=tmp)
            tmp.replace(path)
        finally:
            out.close()
            tmp.unlink(missing_ok=True)
    print(len(grids), "tables", len(records), "search vectors")


class TableIndex:
    def __init__(self, folder, revision, source=None):
        self.sources = catalog()
        with np.load(source or folder / FILE, allow_pickle=False) as z:
            if z["version"].item() != version(revision):
                raise ValueError("Outdated public table index")
            data = json.loads(z["grids"].item())
            specs = [(k, t) for k, m in self.sources.items() for t in m["tables"]]
            grids = [Grid.checked(doc, spec, rows) for (doc, spec), rows in zip(specs, data, strict=True)]
            self.grids = {g.key: g for g in grids}
            self.views = list(views(grids))
            self.matrix = z["vectors"]
            validate(self.matrix, self.views)
            if (
                z["views"].item() != digest(self.views)
                or z["checksum"].item() != sha256(self.matrix.tobytes()).hexdigest()
            ):
                raise ValueError("Mismatched search descriptors")
            self.revision = z["version"].item()
        self.facts = {c.key: c for g in grids for c in cells(g)}

    def rank(self, question, encoder, limit=40):
        """Fuse BM25 and dense ranks at view level, then rerank the matching raw cells."""
        query = encoder.encode([question], query=True)[0]
        dense = np.argsort(-(self.matrix @ query), kind="stable")
        tokens = list(dict.fromkeys(words(question)))[:48]
        lexical = []
        if tokens:
            # The reviewed catalogue is small. Keep FTS local to the worker thread.
            with closing(sqlite3.connect(":memory:")) as db:
                db.execute("CREATE VIRTUAL TABLE terms USING fts5(text)")
                db.executemany(
                    "INSERT INTO terms(rowid,text) VALUES(?,?)",
                    ((i + 1, " ".join(words(view[3]))) for i, view in enumerate(self.views)),
                )
                lexical = [
                    r[0] - 1
                    for r in db.execute(
                        "SELECT rowid FROM terms WHERE terms MATCH ? ORDER BY bm25(terms),rowid",
                        (" OR ".join(f'"{w}"' for w in tokens),),
                    )
                ]
        scores = defaultdict(float)
        for ordering in (dense, lexical):
            for rank, i in enumerate(ordering, 1):
                key = self.views[i][:3]
                scores[key] += 1 / (20 + rank)

        def score(c):
            return (
                scores[c.table, c.row, 0] + 0.45 * scores[c.table, 0, c.column] + 0.2 * scores[c.table, 0, 0]
            )

        return sorted(self.facts.values(), key=lambda c: (-score(c), c.key))[:limit]
