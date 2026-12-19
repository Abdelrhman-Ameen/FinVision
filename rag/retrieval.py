"""Versioned local vector index and hybrid retrieval over the existing evidence library."""

from collections import defaultdict
from contextlib import closing
import hashlib
import json
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
from uuid import UUID, uuid4

import numpy as np

from rag.data_tools import rag_library

from .book_search import book_query
from .embeddings import EMBEDDING_SIZE, MAX_TOKENS, REVISION, LocalEmbeddings, download_model
from .food_decisions import decision_route, search_profile


DATABASE = "evidence.sqlite"

# Logical collections over the same public index. A broad scenario tag alone
# (especially scenario:tax) does not establish jurisdiction or topical relevance.
_SPECIALTIES = {
    "cost_accounting": "costs costing overhead contribution تكلفة تكاليف التكلفة محاسبة التكاليف تعادل",
    "egypt_tax": "tax taxes taxation vat ضريبة ضرائب الضريبي الضريبية الضرايب القيمة المضافة",
    "funding": "finance financing funding investment equity valuation تمويل استثمار تقييم شريك حصة",
    "pricing": "price pricing markup discount تسعير سعر اسعار خصم",
    "working_capital": "liquidity receivables inventory collection payable سيولة تحصيل مخزون موردين",
}
_VOCAB = {name: set(rag_library.words(words)) for name, words in _SPECIALTIES.items()}


def specialties(text, country):
    words = set(rag_library.words(text))
    return {name for name, vocab in _VOCAB.items() if words & vocab
            and (name != "egypt_tax" or country == "EGY")}


def specialty_weight(wanted, row, country):
    if not wanted:
        return 1.0
    matched = specialties(" ".join([row.get("title", ""), *row.get("terms", [])]), country) & wanted
    if "egypt_tax" in wanted and ("egypt_tax" not in matched or "EGY" not in row.get("regions", [])):
        return 0.85
    return 1.15 if matched else 1.0
VECTORS = "embeddings.npz"
VECTOR_SCHEMA = "esis-evidence-v2"
EMBEDDING_SCHEMA = f"{VECTOR_SCHEMA}:{REVISION}:{MAX_TOKENS}"
RESULTS = 6


# Cross-language operations vocabulary. The descriptions enter ranking, never the answer.
OPERATIONS = {
    "loss": ("هالك فاقد تالف تلف هدر باظ waste spoilage shrinkage rejects", "هدر المخزون وقياس الكمية التالفة waste reduction"),
    "cost": ("تكلفة تكاليف تكلفه costs cost costing", "التكلفة لكل وحدة cost per unit"),
    "staff": ("توظيف تعيين موظف عامل عمال hire hiring hires recruiting staff employee employees staffing payroll", "تكلفة التعيين وهامش المبيعات الإضافية incremental staffing"),
    "stock": ("توريد نفاد مخزون supplier reorder", "إعادة الطلب ومدة التوريد reorder point"),
}


def operation_queries(query):
    tokens = query | {w[1:] for w in query if w.startswith("و") and len(w) > 3}
    groups = {k: desc for k, (names, desc) in OPERATIONS.items() if set(rag_library.words(names)) & tokens}
    expansion = list(groups.values())
    if {"loss", "cost"} <= groups.keys():
        expansion.insert(0, "تكلفة الدفعة على الكمية السليمة بعد التلف total delivered cost per saleable unit")
    return expansion[:3]


def applicable_method(record, query):
    """Don't inject production steps into resale or service questions."""
    requires_recipe = {"recipe", "recipes", "portions", "وصفه", "وصفة", "حصص", "حصه", "حصة"}
    operation = set(rag_library.words(record["finding_ar"] + " " + record["text"].split("\n")[-2]))
    process = set(rag_library.words("وصفة وصفات مكونات حصة حصص مطعم وجبة وجبات تحضير مطبخ طبخ recipe restaurant serving portion portions kitchen cooking ingredients prep"))
    return not operation & requires_recipe or bool(query & process)


def corpus_revision() -> str:
    root = rag_library.ROOT
    inputs = [
        *sorted((root / "cards").glob("*.json")),
        root / "coverage" / "sectors.json", root / "coverage" / "scenarios.json",
        root / "evaluation_questions.json",
        root / "data" / "publication_snapshot.json", root / "data" / "indicator_snapshot.json",
        root / "data" / "book_snapshot.json",
        Path(rag_library.__file__),
    ]
    institutional = root / "data" / "institutional_book_snapshot.json"
    if institutional.is_file():
        inputs.append(institutional)
    digest = hashlib.sha256(EMBEDDING_SCHEMA.encode())
    for path in inputs:
        digest.update(path.name.encode())
        # Python source and authored JSON can be checked out with either newline style.
        digest.update(path.read_bytes().replace(b"\r\n", b"\n"))
    return digest.hexdigest()


def semantic_records(database: Path) -> tuple[int, list[dict]]:
    with closing(rag_library.connect_readonly(database)) as connection:
        count, = connection.execute("SELECT COUNT(*) FROM evidence").fetchone()
        # Abstracts sort before page excerpts under the same bibliographic ID.
        rows = connection.execute("""
            SELECT evidence.payload
            FROM (SELECT COALESCE(MAX(CASE WHEN id = document_id || '-abstract' THEN id END), MIN(id)) AS id
                  FROM evidence GROUP BY document_id) AS representatives
            JOIN evidence USING (id) ORDER BY evidence.id
        """)
        return count, [json.loads(payload) for (payload,) in rows]


def vector_text(record: dict) -> str:
    title = record["title"]
    if record["origin"] == "curated":
        return "\n".join((title, record["text"], " ".join(record["terms"])))
    if record["publication_type"] == "Open textbook":
        return "\n".join((title, " ".join(record["terms"])))
    # The complete evidence stays in FTS. The semantic index represents each source once.
    lead = " ".join(record["text"].split()[:18])
    return f"{title}\n{lead}"


def load_vectors(path: Path, records: list[dict], revision: str) -> np.ndarray:
    with np.load(path, allow_pickle=False) as index:
        if str(index["revision"].item()) != revision:
            raise ValueError("The knowledge base changed. Run prepare to rebuild the index.")
        if index["ids"].tolist() != [record["id"] for record in records]:
            raise ValueError("The vector index and the source records do not match. Run prepare.")
        if (str(index["embedding_schema"].item()) != EMBEDDING_SCHEMA or
                index["hashes"].tolist() != [hashlib.sha256(vector_text(r).encode()).hexdigest() for r in records]):
            raise ValueError("Evidence and embeddings do not match. Run prepare.")
        vectors = index["vectors"]
    if vectors.dtype != np.float32 or vectors.shape != (len(records), EMBEDDING_SIZE):
        raise ValueError("Invalid embedding index dimensions. Run prepare.")
    if not np.isfinite(vectors).all() or not np.allclose(np.linalg.norm(vectors, axis=1), 1, atol=1e-3):
        raise ValueError("Invalid normalized vectors. Run prepare.")
    return vectors


def active_index(cache: Path) -> Path:
    pointer = cache / "public-index"
    if not pointer.exists():
        return cache  # Existing flat-layout installations remain usable.
    return cache / "public-indexes" / UUID(pointer.read_text("ascii")).hex


def prepare(cache: Path) -> dict:
    cache.mkdir(parents=True, exist_ok=True)
    download_model(cache / "model")
    revision = corpus_revision()
    active = active_index(cache)
    database = active / DATABASE
    vector_file = active / VECTORS
    previous = {}
    if database.is_file() and vector_file.is_file():
        count, representatives = semantic_records(database)
        try:
            load_vectors(vector_file, representatives, revision)
            return {"indexed": count, "embedded_sources": len(representatives),
                    "cached": True, "embedding_dimensions": EMBEDDING_SIZE}
        except (OSError, KeyError, ValueError):
            pass
        try:
            with np.load(vector_file, allow_pickle=False) as index:
                if str(index["embedding_schema"].item()) == EMBEDDING_SCHEMA:
                    vectors = index["vectors"]
                    valid = (vectors.shape == (len(index["hashes"]), EMBEDDING_SIZE)
                             and vectors.dtype == np.float32 and np.isfinite(vectors).all()
                             and np.allclose(np.linalg.norm(vectors, axis=1), 1, atol=1e-3))
                    if valid:
                        previous = dict(zip(index["hashes"].tolist(), vectors))
        except (OSError, KeyError, ValueError):
            pass

    generations = cache / "public-indexes"
    generations.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=generations) as working:
        stage = Path(working) / "index"
        stage.mkdir()
        result = build_generation(cache, stage, revision, previous)
        # A generation switch must never silently remove previously enabled indexes.
        from . import passage_index, table_index

        for extra in (passage_index, table_index):
            if (active / extra.FILE).is_file():
                extra.build(cache, target=stage)
        if corpus_revision() != revision:
            raise ValueError("Sources changed during indexing. Run prepare again.")
        generation = uuid4().hex
        with NamedTemporaryFile(dir=cache, delete=False) as marker:
            pointer = Path(marker.name)
        try:
            pointer.write_text(generation, encoding="ascii")
            stage.rename(generations / generation)
            pointer.replace(cache / "public-index")
        finally:
            pointer.unlink(missing_ok=True)
        return result


def build_generation(cache, stage, revision, previous):
    database = stage / DATABASE
    vector_file = stage / VECTORS
    rag_library.build_index(database)
    count, representatives = semantic_records(database)
    texts = [vector_text(record) for record in representatives]
    hashes = [hashlib.sha256(body.encode()).hexdigest() for body in texts]
    matrix = np.empty((len(texts), EMBEDDING_SIZE), dtype=np.float32)
    missing = []
    for index, digest in enumerate(hashes):
        if digest in previous:
            matrix[index] = previous[digest]
        else:
            missing.append(index)
    missing.sort(key=lambda index: len(texts[index]))
    if missing:
        encoder = LocalEmbeddings(cache / "model")
        batch_size = 80
        for position in range(0, len(missing), batch_size):
            batch = missing[position : position + batch_size]
            matrix[batch] = encoder.encode([texts[index] for index in batch])
            if position % (batch_size * 10) == 0:
                print(f"Embedded {position + len(batch)}/{len(missing)} source representatives", flush=True)
    with NamedTemporaryFile(dir=stage, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            np.savez_compressed(
                stream, ids=np.asarray([record["id"] for record in representatives]),
                revision=revision, vectors=matrix, hashes=np.asarray(hashes), embedding_schema=EMBEDDING_SCHEMA,
            )
            stream.close()
            load_vectors(temporary, representatives, revision)
            temporary.replace(vector_file)
        finally:
            stream.close()
            temporary.unlink(missing_ok=True)
    return {"indexed": count, "embedded_sources": len(representatives),
            "reused_embeddings": len(texts) - len(missing), "cached": False, "embedding_dimensions": EMBEDDING_SIZE}


class HybridRetriever:
    def __init__(self, cache: Path):
        active = active_index(cache)
        self.database = active / DATABASE
        self.indexed_records, self.representatives = semantic_records(self.database)
        with np.load(active / VECTORS, allow_pickle=False) as index:
            revision = str(index["revision"].item())
        from .passage_index import FILE, PassageIndex
        from .table_index import FILE as TABLE_FILE, TableIndex

        self.tables = TableIndex(active, revision) if (active / TABLE_FILE).exists() else None
        self.revision = revision
        self.generation = active
        self.passage_index = PassageIndex(active, revision) if (active / FILE).is_file() else None
        self.vectors = load_vectors(active / VECTORS, self.representatives, revision)
        self.by_id = {record["id"]: record for record in self.representatives}
        self.encoder = LocalEmbeddings(cache / "model")

    def methods(self, question, country, facet, limit=8, *, goals=()):
        """Rank the eligible public methods on the original request. Facets are a soft signal."""
        eligible = [(i, r) for i, r in enumerate(self.representatives)
                    if r.get("origin") == "curated" and r.get("kind") == "practice"
                    and r.get("application_ar") and "GLOBAL" in r.get("regions", [])]
        if not eligible:
            return []
        queries = [question, *goals]
        query = set(rag_library.words(" ".join(queries)))
        eligible = [(i, r) for i, r in eligible if applicable_method(r, query)]
        if not eligible:
            return []
        operations = operation_queries(query)
        queries.extend(operations)
        # Reward rare domain terms, not common words such as "shop" and "business".
        terms = [set(rag_library.words(" ".join([r["title"], *r["terms"], r["finding_ar"], r["application_ar"], r["text"].split("\n")[-2]])))
                 for _,r in eligible]
        freq = {t: sum(t in doc for doc in terms) for t in query}
        embedding = self.encoder.encode(queries, query=True)
        scores = self.vectors[[i for i,_ in eligible]] @ embedding.T
        direct = scores[:, :1+len(goals)].max(axis=1)
        similarity = .65 * direct + .35 * scores.max(axis=1)
        wanted = specialties(question, country)
        ranked = []
        for (_, r), vocab, cosine in zip(eligible, terms, similarity, strict=True):
            overlap = sum(1/(freq[t]**.5) for t in query & vocab)
            score = float(cosine) + .04*overlap + .012*(f"retail:{facet}" in r["terms"])
            ranked.append((score * specialty_weight(wanted, r, country), r))
        # Keep one direct candidate from each query before filling by combined score.
        pool = [eligible[i][1] for i in scores.argmax(axis=0)] if goals or operations else []
        pool.extend(r for _,r in sorted(ranked, key=lambda x: (-x[0], x[1]["id"])))
        return list({r["id"]: r for r in pool}.values())[:limit]

    def passages(self, question, rows):
        """Rescore retrieved publisher excerpts by content, not just parent document vectors."""
        positions = [i for i,r in enumerate(rows) if r["origin"] == "publisher"]
        if len(positions) < 2:
            return rows
        passages = [rows[i] for i in positions]
        texts = [r["text"] for r in passages]
        vectors = self.encoder.encode(texts)
        similarities = vectors @ self.encoder.encode([question], query=True)[0]
        result = list(rows)
        order = sorted(range(len(passages)), key=lambda i: -float(similarities[i]) + .003*i)
        for i,j in zip(positions, order, strict=True):
            result[i] = passages[j]
        return result

    def check_facet(self, question, country, planned):
        """Correct a mismatched topic only when the evidence strongly supports another one."""
        ignored = set(rag_library.words("مصر مصري محل متجر شركة بيع مشروع اسعار مصرية ارقام تشغيل small store business shop price egypt"))
        terms = set(rag_library.words(question)) - ignored
        pool = []
        for i, row in enumerate(self.representatives):
            topics = [tag.removeprefix("retail:") for tag in row["terms"] if tag.startswith("retail:")]
            if topics and (country in row["regions"] or "GLOBAL" in row["regions"]):
                overlap = terms.intersection(rag_library.words(" ".join(tag for tag in row["terms"] if not tag.startswith("retail:"))))
                pool.append((i, topics[0], len(overlap)))
        if not pool:
            return planned
        vector = self.encoder.encode([question], query=True)[0]
        similarity = self.vectors[[i for i, _, _ in pool]] @ vector
        rankings = {}
        for (_, facet, overlap), score in zip(pool, similarity, strict=True):
            adjusted = float(score) + .022 * min(overlap, 4)
            rankings[facet] = max(rankings.get(facet, (0,0)), (adjusted, overlap))
        strongest, (score, overlap) = max(rankings.items(), key=lambda pair: pair[1])
        if strongest == planned or overlap < 2:
            return planned
        if strongest in {"regulation","tax"} and planned not in {"regulation","tax","payments"}:
            return planned
        planned_score = rankings.get(planned, (0,0))[0]
        if planned == "general":
            return strongest if score >= .90 else planned
        return strongest if score >= .85 and score - planned_score >= .028 else planned

    def focused_search(self, question, country, facet, limit):
        """Rank verified cards for the requested decision by relevance, geography and source diversity."""
        pool = [(i, row) for i, row in enumerate(self.representatives)
                if f"retail:{facet}" in row["terms"] and (country in row["regions"] or "GLOBAL" in row["regions"])]
        if not pool:
            return []
        vector = self.encoder.encode([question], query=True)[0]
        similarity = self.vectors[[i for i, _ in pool]] @ vector
        query_terms = set(rag_library.words(question))
        ranked = []
        for (_, row), score in zip(pool, similarity, strict=True):
            overlap = query_terms.intersection(rag_library.words(" ".join(row["terms"])))
            geography = 0.035 if country in row["regions"] else 0
            ranked.append((float(score) + min(len(overlap), 5)*.014 + geography, row))
        ranked.sort(key=lambda entry: (-entry[0], entry[1]["id"]))
        selected, duplicates, websites = [], [], set()
        for _, row in ranked:
            bucket = selected if row["source"] not in websites else duplicates
            bucket.append(row)
            websites.add(row["source"])
        candidates = selected + duplicates
        count = min(limit, 4)
        result = candidates[:count]
        if count >= 3 and facet not in {"regulation","tax"}:
            methods = [row for row in candidates if row["kind"] == "practice"]
            if methods and not any(row["kind"] == "practice" for row in result[:3]):
                result[2] = methods[0]
                result = list(dict.fromkeys(row["id"] for row in result))
                by_id = {row["id"]:row for row in candidates}
                return [by_id[key] for key in result]
        return result

    def search(self, question: str, country: str = "EGY", limit: int = RESULTS, *, facet="general",
               search_terms="", use_decision_profile=True) -> list[dict]:
        if limit <= 0 or not rag_library.words(question):
            return []
        if book_request := book_query(question):
            from .passage_index import expand_parents

            terms, egypt = book_request
            with closing(rag_library.connect_readonly(self.database)) as db:
                books = rag_library.rank(
                    db, terms, limit=limit, country=country, book_search=True, egypt_books=egypt
                )
                if self.passage_index is not None and not egypt:
                    queries = self.encoder.encode([question, terms], query=True)
                    children = self.passage_index.find(self.database, queries, limit=90)
                    ids = {
                        r[0]
                        for r in db.execute(
                            "SELECT document_id FROM source_topics WHERE topic='type:book-text'"
                        )
                    }
                    ranks = {r["id"]: 1 / (20 + i) for i, r in enumerate(books)}
                    selected = {r["id"]: r for r in books}
                    for i, r in enumerate(children):
                        if r["document_id"] in ids and r["kind"] == "licensed_passage":
                            ranks[r["id"]] = ranks.get(r["id"], 0) + 0.85 / (20 + i)
                            selected[r["id"]] = r
                    unique = {}
                    for key in sorted(ranks, key=lambda k: -ranks[k]):
                        item = selected[key]
                        unique.setdefault(item["document_id"], item)
                    books = list(unique.values())[:limit]
            return expand_parents(self.database, books)
        focused_query = f"{question}\n{search_terms}" if search_terms else question
        focused = self.focused_search(focused_query, country, facet, limit) if facet != "general" else []
        if focused and not search_terms and use_decision_profile:
            return focused
        route = decision_route(question) if use_decision_profile else None
        anchor_ids, expansion, scenario = search_profile(route, country)
        if route == "retail_feasibility":
            # These two records support market testing and unit economics across retail sectors.
            # A country match alone cannot make a commodity or macro report evidence of shop profitability.
            return [self.by_id[key] for key in anchor_ids if key in self.by_id][:limit]
        food_sector = route in {"profit", "branch"}
        search_queries = list(dict.fromkeys(filter(None, (question, expansion, search_terms))))
        expanded_question = "\n".join(search_queries)
        with closing(rag_library.connect_readonly(self.database)) as db:
            lexical = rag_library.rank(db, expanded_question, limit=25, country=country,
                                       sector="food" if food_sector else None, scenario=scenario)
            # For specific decisions, prefer candidates linked to both sector and scenario.
            linked = set()
            if food_sector:
                linked = {row[0] for row in db.execute(
                    "SELECT document_id FROM source_topics WHERE topic = 'topic:food' INTERSECT "
                    "SELECT document_id FROM source_topics WHERE topic = ?", (f"scenario:{scenario}",)
                )}
        queries = self.encoder.encode(search_queries, query=True)
        similarities = (self.vectors @ queries.T).max(axis=1)
        dense = np.argsort(-similarities, kind="stable")[:50]
        combined = defaultdict(float)
        lexical_by_source = {item["document_id"]: item["id"] for item in lexical}
        contextual = {item["id"]: item for item in lexical}
        for rank, hit in enumerate(lexical, 1):
            combined[hit["id"]] += 1.15 / (24 + rank)
        for rank, index in enumerate(dense, 1):
            if similarities[index] >= 0.73:
                source = self.representatives[index]
                identifier = lexical_by_source.get(source["document_id"], source["id"])
                contextual.setdefault(identifier, source)
                combined[identifier] += 1.0 / (24 + rank)
        if self.passage_index is not None:
            for rank, row in enumerate(self.passage_index.find(self.database, queries), 1):
                contextual[row["id"]] = row
                # Page similarity should refine a source hit without displacing a
                # directly matched curated fact solely because a book has more pages.
                weight = 1.1 if not use_decision_profile else .55
                if row["id"] not in combined or not use_decision_profile:
                    combined[row["id"]] += weight / (24 + rank)
        wanted = specialties(question, country)
        best = sorted(
            combined,
            key=lambda identifier: (
                -combined[identifier] * (1 + (rag_library.geography_boost(contextual[identifier], country) - 1) / 2)
                * specialty_weight(wanted, contextual[identifier], country)
                * (1.2 if contextual[identifier]["document_id"] in linked else 1.0),
                identifier,
            ),
        )
        result, sources = [], set()
        focused_ids = [item["id"] for item in focused[:max(1, limit // 2)]]
        for identifier in [*(key for key in anchor_ids if key in self.by_id), *focused_ids, *best, *(r["id"] for r in focused)]:
            record = contextual[identifier] if identifier in contextual else self.by_id[identifier]
            if record["document_id"] not in sources:
                result.append(record)
                sources.add(record["document_id"])
                if len(result) == limit:
                    break
        from .passage_index import expand_parents
        return expand_parents(self.database,result)
