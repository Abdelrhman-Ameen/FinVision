"""Optional passage vectors tied to one immutable SQLite generation."""

from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
from tempfile import NamedTemporaryFile

import numpy as np

from .data_tools.rag_library import connect_readonly
from .embeddings import LocalEmbeddings, EMBEDDING_SIZE, REVISION
from .retrieval import active_index, DATABASE, VECTORS

FILE = "passages-v1.npz"


def passages(database):
    with closing(connect_readonly(database)) as connection:
        for key, payload in connection.execute("SELECT id,payload FROM evidence ORDER BY id"):
            row = json.loads(payload)
            if row["origin"] != "publisher":
                continue
            text = row["text"]
            for start in range(0, len(text), 585):
                yield key, start, text[start : start + 685]
                if start + 685 >= len(text):
                    break


def signature(revision):
    return sha256(("passage:685:585:" + REVISION + revision).encode()).hexdigest()


def build(cache, encoder=None):
    directory = active_index(cache)
    with np.load(directory / VECTORS, allow_pickle=False) as archive:
        revision = str(archive["revision"].item())
    rows = list(passages(directory / DATABASE))
    if not rows:
        return
    matrix = np.empty((len(rows), EMBEDDING_SIZE), dtype="float32")
    encoder = encoder or LocalEmbeddings(cache / "model")
    order = sorted(range(len(rows)), key=lambda i: len(rows[i][2]))
    batch_size = 64
    for start in range(0, len(order), batch_size):
        indices = order[start : start + batch_size]
        matrix[indices] = encoder.encode([rows[i][2] for i in indices])
        if start % (batch_size * 100) == 0:
            print(start, len(rows), flush=True)
    if not np.allclose(np.linalg.norm(matrix, axis=1), 1, atol=0.002):
        raise ValueError("Invalid passage matrix")
    with NamedTemporaryFile(dir=directory, delete=False) as stream:
        path = Path(stream.name)
        try:
            np.savez(
                stream,
                revision=signature(revision),
                vectors=matrix.astype("float16"),
                ids=np.asarray([r[0] for r in rows]),
                offsets=np.asarray([r[1] for r in rows], dtype=np.int32),
            )
            stream.close()
            path.replace(directory / FILE)
        finally:
            stream.close()
            path.unlink(missing_ok=True)
    print(len(rows), "indexed passages", flush=True)


class PassageIndex:
    def __init__(self, folder, revision):
        with np.load(folder / FILE, allow_pickle=False) as archive:
            if archive["revision"].item() != signature(revision):
                raise ValueError("Mismatched passage generation")
            self.ids = archive["ids"]
            self.offsets = archive["offsets"]
            self.matrix = archive["vectors"].astype("float32")
        if (
            len(self.ids) != len(self.offsets)
            or self.matrix.shape != (len(self.ids), EMBEDDING_SIZE)
            or not np.allclose(np.linalg.norm(self.matrix, axis=1), 1, atol=0.005)
        ):
            raise ValueError("Corrupted passage index")

    def find(self, database, queries, limit=36):
        similarity = (self.matrix @ queries.T).max(axis=1)
        hits = np.argsort(-similarity, kind="stable")[:limit]
        offsets = {}
        for index in hits:
            if similarity[index] >= 0.73:
                offsets.setdefault(str(self.ids[index]), int(self.offsets[index]))
        if not offsets:
            return []
        with closing(connect_readonly(database)) as connection:
            rows = {
                key: json.loads(payload)
                for key, payload in connection.execute(
                    "SELECT id,payload FROM evidence WHERE id IN (" + ",".join("?" for _ in offsets) + ")",
                    tuple(offsets),
                )
            }
        result = []
        for key, offset in offsets.items():
            row = rows[key]
            start = max(0, offset - 350)
            row["text"] = row["text"][start : start + 1900]
            row["passage_offset"] = offset
            result.append(row)
        return result


if __name__ == "__main__":
    from .settings import Settings

    build(Settings.load().cache)
