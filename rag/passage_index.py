"""Optional passage vectors tied to one immutable SQLite generation."""

from contextlib import closing
from hashlib import sha256
import json
import re
from pathlib import Path
from tempfile import NamedTemporaryFile

import numpy as np

from .data_tools.rag_library import connect_readonly
from .embeddings import LocalEmbeddings, EMBEDDING_SIZE, REVISION
from .retrieval import active_index, DATABASE, VECTORS, EMBEDDING_SCHEMA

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


def expand_parents(database, records):
    """Resolve a child to same-page neighbours, bounded to the exact verifier window."""
    result = []
    with closing(connect_readonly(database)) as conn:
        for row in records:
            if row.get("origin") != "publisher" or "parent_id" in row:
                result.append(row)
                continue
            found = conn.execute("SELECT payload FROM evidence WHERE id=?", (row["id"],)).fetchone()
            if not found:
                result.append(row)
                continue
            original = json.loads(found[0])
            key = row["id"]
            page = original.get("pdf_page")
            doc = original.get("document_id")
            children = [(key, original)]
            parent = key
            match = re.fullmatch(r"(.+-p[0-9]+-)([0-9]+)", key)
            if match and page and doc and original.get("kind") == "licensed_passage":
                prefix = match[1]
                siblings = []
                for k, payload in conn.execute(
                    "SELECT id,payload FROM evidence WHERE id>=? AND id<?", (prefix, prefix + ":")
                ):
                    other = json.loads(payload)
                    if k[len(prefix) :].isdigit() and all(
                        original.get(f) == other.get(f)
                        for f in ("pdf_page", "document_id", "origin", "kind", "source", "license")
                    ):
                        siblings.append((k, other))
                children = sorted(siblings, key=lambda x: int(x[0][len(prefix) :]))
                parent = f"{doc}:page:{page}"
            text = ""
            spans = []
            for k, item in children:
                if text:
                    text += "\n"
                spans.append((k, len(text), len(text) + len(item["text"])))
                text += item["text"]
            start, end = next((a, b) for k, a, b in spans if k == key)
            offset = row.get("passage_offset", 0)
            if not 0 <= offset < max(end - start, 1):
                raise ValueError("Invalid child offset")
            # Keep the matching child visible even for a page larger than the context budget.
            left = max(0, min(start + offset - 500, len(text) - 1900))
            if end - start <= 1900:
                left = max(0, min(start, max(left, end - 1900)))
            right = min(len(text), left + 1900)
            result.append(
                dict(
                    row,
                    text=text[left:right],
                    parent_id=parent,
                    parent_start=left,
                    child_ids=[k for k, a, b in spans if b > left and a < right],
                    child_start=start + offset - left,
                )
            )
    return result


def signature(revision):
    return sha256(("passage:685:585:" + REVISION + revision).encode()).hexdigest()


def incremental(cache, previous, texts, encoder=None, *, legacy=None, batch_size=64):
    """Reuse vectors by encoder schema and exact input bytes, even after a reorder."""
    keys = [sha256((EMBEDDING_SCHEMA + "\0" + text).encode()).hexdigest() for text in texts]
    matrix = np.empty((len(keys), EMBEDDING_SIZE), dtype=np.float32)
    old = {}
    if previous.is_file():
        with np.load(previous, allow_pickle=False) as data:
            if "hashes" in data:
                old_keys = data["hashes"].astype("U64").tolist()
            elif legacy and legacy(data):
                old_keys = keys
            else:
                old_keys = []
            if old_keys:
                vectors = data["vectors"]
                if vectors.shape != (len(old_keys), EMBEDDING_SIZE) or not np.allclose(
                    np.linalg.norm(vectors, axis=1), 1, atol=0.005
                ):
                    raise ValueError("Corrupted cached embeddings")
                old = dict(zip(old_keys, range(len(old_keys)), strict=True))
    missing = {}
    for i, k in enumerate(keys):
        if k in old:
            matrix[i] = vectors[old[k]]
        else:
            missing.setdefault(k, []).append(i)
    if missing:
        encoder = encoder or LocalEmbeddings(cache / "model")
        order = sorted(missing, key=lambda k: len(texts[missing[k][0]]))
        for start in range(0, len(order), batch_size):
            batch = order[start : start + batch_size]
            result = encoder.encode([texts[missing[k][0]] for k in batch])
            for k, v in zip(batch, result, strict=True):
                matrix[missing[k]] = v
    print(f"{len(keys)} inputs, {len(missing)} fresh embeddings", flush=True)
    return matrix, np.asarray(keys, dtype="S64")


def build(cache, encoder=None, *, target=None):
    directory = target or active_index(cache)
    with np.load(directory / VECTORS, allow_pickle=False) as archive:
        revision = str(archive["revision"].item())
    rows = list(passages(directory / DATABASE))
    if not rows:
        return
    previous = active_index(cache) / FILE

    def legacy(data):
        return (
            data["revision"].item() == signature(revision)
            and data["ids"].tolist() == [r[0] for r in rows]
            and data["offsets"].tolist() == [r[1] for r in rows]
        )

    matrix, keys = incremental(cache, previous, [r[2] for r in rows], encoder, legacy=legacy)
    if not np.allclose(np.linalg.norm(matrix, axis=1), 1, atol=0.005):
        raise ValueError("Invalid passage matrix")
    with NamedTemporaryFile(dir=directory, delete=False) as stream:
        path = Path(stream.name)
        try:
            np.savez(
                stream,
                revision=signature(revision),
                hashes=keys,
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
