from collections import Counter
from dataclasses import dataclass
import hashlib
import json
import math
from pathlib import Path
import sqlite3
from typing import Any
from app.embeddings import cosine_similarity
from app.models import KnowledgeHit
from app.rag.intents import detect_intent, detect_intent_with_confidence
from app.rag.text import char_ngrams, stem_token, tokenize

SEED_FILE = Path(__file__).resolve().parent.parent / "kb_seed.json"
EMBEDDINGS_FILE = Path(__file__).resolve().parent.parent / "kb_embeddings.json"
SEMANTIC_ABS_FLOOR = 0.67
SEMANTIC_ABS_SPAN = 0.20
ABS_INTENT_REFINE_THRESHOLD = 0.48


@dataclass
class SearchMeta:
    rag_mode: str = "lexical"  # "hybrid" | "lexical" | "lexical_degraded"
    degraded: bool = False
    error_kind: str | None = None


def doc_content_hash(doc: dict) -> str:
    payload = f"{doc['doc_id']}|{doc['title']}|{' '.join(doc.get('keywords', []))}|{doc['content']}|{doc.get('analogy', '')}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def doc_embed_text(doc: dict) -> str:
    kw = ", ".join(doc.get("keywords", []))
    return f"{doc['title']}. Ключові слова: {kw}. {doc['content']} {doc.get('analogy', '')}"


class FootballKnowledgeBase:
    def __init__(
        self,
        db_path: str = ":memory:",
        seed_path: Path = SEED_FILE,
        embeddings_path: Path = EMBEDDINGS_FILE,
        embedder: Any | None = None,
    ) -> None:
        self.db_path = db_path
        self.seed_path = seed_path
        self.embeddings_path = embeddings_path
        self.embedder = embedder
        self.docs: list[dict] = []
        self._doc_tokens: list[list[str]] = []
        self._doc_freqs: Counter[str] = Counter()
        self._avgdl: float = 1.0
        self._doc_ngrams: list[Counter[str]] = []
        self._ngram_idf: dict[str, float] = {}
        self._doc_vectors: list[list[float] | None] = []
        self.last_search_meta: SearchMeta = SearchMeta()
        self._load_and_index()

    def _load_precomputed_vectors(self) -> dict[str, dict]:
        if not self.embeddings_path or not self.embeddings_path.exists():
            return {}
        try:
            data = json.loads(self.embeddings_path.read_text(encoding="utf-8"))
            return data.get("vectors", {}) if isinstance(data, dict) else {}
        except Exception:
            return {}

    def _ensure_schema(self, conn: sqlite3.Connection) -> None:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS kb_documents (
                doc_id TEXT PRIMARY KEY,
                category TEXT NOT NULL,
                title TEXT NOT NULL,
                keywords_json TEXT NOT NULL,
                content TEXT NOT NULL,
                analogy TEXT NOT NULL,
                law_number INTEGER,
                content_hash TEXT NOT NULL DEFAULT '',
                embedding_json TEXT NOT NULL DEFAULT ''
            )
            """
        )
        cols = {row[1] for row in conn.execute("PRAGMA table_info(kb_documents)").fetchall()}
        if "law_number" not in cols:
            conn.execute("ALTER TABLE kb_documents ADD COLUMN law_number INTEGER")
        if "content_hash" not in cols:
            conn.execute("ALTER TABLE kb_documents ADD COLUMN content_hash TEXT NOT NULL DEFAULT ''")
        if "embedding_json" not in cols:
            conn.execute("ALTER TABLE kb_documents ADD COLUMN embedding_json TEXT NOT NULL DEFAULT ''")

    def _sync_sqlite(self, raw_docs: list[dict]) -> list[dict]:
        if self.db_path != ":memory:":
            parent = Path(self.db_path).parent
            if parent:
                parent.mkdir(parents=True, exist_ok=True)
        precomputed = self._load_precomputed_vectors()
        conn = sqlite3.connect(self.db_path, check_same_thread=False)
        try:
            self._ensure_schema(conn)
            existing_rows = conn.execute(
                "SELECT doc_id, content_hash, embedding_json FROM kb_documents"
            ).fetchall()
            existing_emb = {r[0]: (r[1] or "", r[2] or "") for r in existing_rows}

            seed_ids = [d["doc_id"] for d in raw_docs]
            if seed_ids:
                placeholders = ",".join("?" for _ in seed_ids)
                conn.execute(f"DELETE FROM kb_documents WHERE doc_id NOT IN ({placeholders})", seed_ids)

            pending_embed: list[tuple[dict, str]] = []
            resolved_emb: dict[str, str] = {}

            for d in raw_docs:
                h = doc_content_hash(d)
                prev_hash, prev_json = existing_emb.get(d["doc_id"], ("", ""))
                if prev_hash == h and prev_json:
                    resolved_emb[d["doc_id"]] = prev_json
                    continue
                pre = precomputed.get(d["doc_id"])
                if pre and pre.get("hash") == h and pre.get("embedding"):
                    resolved_emb[d["doc_id"]] = json.dumps(pre["embedding"])
                    continue
                pending_embed.append((d, h))

            if pending_embed and self.embedder is not None:
                vecs = self.embedder.embed_texts([doc_embed_text(d) for d, _ in pending_embed])
                if vecs and len(vecs) == len(pending_embed):
                    for (d, _), vec in zip(pending_embed, vecs):
                        resolved_emb[d["doc_id"]] = json.dumps(vec)

            for d in raw_docs:
                h = doc_content_hash(d)
                emb_json = resolved_emb.get(d["doc_id"], "")
                conn.execute(
                    """
                    INSERT OR REPLACE INTO kb_documents (
                        doc_id, category, title, keywords_json, content, analogy,
                        law_number, content_hash, embedding_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        d["doc_id"],
                        d["category"],
                        d["title"],
                        json.dumps(d.get("keywords", []), ensure_ascii=False),
                        d["content"],
                        d.get("analogy", ""),
                        d.get("law_number"),
                        h,
                        emb_json,
                    ),
                )
            conn.commit()
            rows = conn.execute(
                """
                SELECT doc_id, category, title, keywords_json, content, analogy,
                       law_number, content_hash, embedding_json
                FROM kb_documents
                ORDER BY doc_id
                """
            ).fetchall()
            return [
                {
                    "doc_id": r[0],
                    "category": r[1],
                    "title": r[2],
                    "keywords": json.loads(r[3]),
                    "content": r[4],
                    "analogy": r[5],
                    "law_number": r[6],
                    "content_hash": r[7],
                    "embedding": json.loads(r[8]) if r[8] else None,
                }
                for r in rows
            ]
        finally:
            conn.close()

    def _load_and_index(self) -> None:
        raw_docs = json.loads(self.seed_path.read_text(encoding="utf-8"))
        self.docs = self._sync_sqlite(raw_docs)
        n_docs = max(1, len(self.docs))
        self._doc_tokens = []
        self._doc_freqs = Counter()
        self._doc_ngrams = []
        self._doc_vectors = []
        ngram_df: Counter[str] = Counter()

        for d in self.docs:
            title_toks = tokenize(d["title"])
            kw_toks = tokenize(" ".join(d["keywords"]))
            body_toks = tokenize(f"{d['content']} {d['analogy']}")
            toks = title_toks * 3 + kw_toks * 2 + body_toks
            self._doc_tokens.append(toks)
            for tok in set(toks):
                self._doc_freqs[tok] += 1
            full_text = f"{d['title']} {' '.join(d['keywords'])} {d['content']} {d['analogy']}"
            ngs = char_ngrams(full_text)
            self._doc_ngrams.append(ngs)
            for ng in ngs:
                ngram_df[ng] += 1
            self._doc_vectors.append(d.get("embedding"))

        self._avgdl = sum(len(t) for t in self._doc_tokens) / n_docs
        self._ngram_idf = {
            ng: math.log((n_docs + 1) / (df + 1)) + 1.0 for ng, df in ngram_df.items()
        }

    def count(self) -> int:
        return len(self.docs)

    def ifab_law_numbers(self) -> list[int]:
        return sorted({int(d["law_number"]) for d in self.docs if d.get("law_number") is not None})

    def vector_stats(self) -> dict:
        indexed = sum(1 for v in self._doc_vectors if v)
        return {
            "total_docs": len(self.docs),
            "indexed_vectors": indexed,
            "ifab_laws_covered": len(self.ifab_law_numbers()),
            "live_embeddings": self.embedder is not None,
        }

    def _bm25_scores(self, q_tokens: list[str]) -> list[float]:
        n_docs = len(self.docs)
        if not q_tokens or n_docs == 0:
            return [0.0] * n_docs
        k1, b = 1.5, 0.45
        scores = []
        for toks in self._doc_tokens:
            tf_map = Counter(toks)
            dl = max(1, len(toks))
            s = 0.0
            for qt in q_tokens:
                df = self._doc_freqs.get(qt, 0)
                if df == 0:
                    continue
                idf = math.log(1.0 + (n_docs - df + 0.5) / (df + 0.5))
                tf = tf_map[qt]
                s += idf * (tf * (k1 + 1.0)) / (tf + k1 * (1.0 - b + b * dl / self._avgdl))
            scores.append(s)
        stemmed_unique = list(dict.fromkeys(stem_token(t) for t in q_tokens))
        max_idf = math.log(1.0 + (n_docs + 0.5) / 0.5)
        ceiling = 0.0
        for st in stemmed_unique:
            df = self._doc_freqs.get(st, 0)
            idf = math.log(1.0 + (n_docs - df + 0.5) / (df + 0.5)) if df > 0 else max_idf
            ceiling += idf * (k1 + 1.0)
        ceiling = max(ceiling, 1.0)
        return [min(1.0, s / ceiling) for s in scores]

    def _ngram_cosine_score(self, q_ngrams: Counter[str], d_ngrams: Counter[str]) -> float:
        if not q_ngrams or not d_ngrams:
            return 0.0
        dot = 0.0
        q_norm = 0.0
        d_norm = 0.0
        for ng, q_tf in q_ngrams.items():
            w_q = q_tf * self._ngram_idf.get(ng, 1.0)
            q_norm += w_q * w_q
            if ng in d_ngrams:
                w_d = d_ngrams[ng] * self._ngram_idf.get(ng, 1.0)
                dot += w_q * w_d
        for ng, d_tf in d_ngrams.items():
            w_d = d_tf * self._ngram_idf.get(ng, 1.0)
            d_norm += w_d * w_d
        denom = math.sqrt(q_norm) * math.sqrt(d_norm)
        return dot / denom if denom > 0 else 0.0

    def _semantic_scores(
        self,
        query: str,
        request_id: str = "search",
    ) -> tuple[list[float] | None, SearchMeta]:
        if self.embedder is None or not any(self._doc_vectors):
            return None, SearchMeta(rag_mode="lexical", degraded=False, error_kind=None)

        if hasattr(self.embedder, "embed_query_with_status"):
            outcome = self.embedder.embed_query_with_status(query, request_id=request_id)
            q_vec, err_kind = outcome.vector, outcome.error_kind
        else:
            q_vec = self.embedder.embed_query(query)
            err_kind = None if q_vec else "embedding_failed"

        if not q_vec:
            return None, SearchMeta(
                rag_mode="lexical_degraded",
                degraded=True,
                error_kind=err_kind or "embedding_failed",
            )

        raw_sims = [
            cosine_similarity(q_vec, d_vec) if d_vec else 0.0
            for d_vec in self._doc_vectors
        ]
        scores = [
            round(max(0.0, min(1.0, (s - SEMANTIC_ABS_FLOOR) / SEMANTIC_ABS_SPAN)), 4)
            for s in raw_sims
        ]
        return scores, SearchMeta(rag_mode="hybrid", degraded=False, error_kind=None)

    def search_with_meta(
        self,
        query: str,
        top_k: int = 3,
        min_score: float = 0.20,
        request_id: str = "search",
        override_intent: str | None = None,
        search_query: str | None = None,
    ) -> tuple[str, list[KnowledgeHit], SearchMeta]:
        if override_intent is not None:
            intent, intent_explicit = override_intent, True
        else:
            intent, intent_explicit = detect_intent_with_confidence(query)

        effective_query = (
            f"{query} {search_query}".strip()
            if search_query and search_query.strip()
            else query
        )
        q_tokens = tokenize(effective_query)
        q_ngrams = char_ngrams(effective_query)
        bm25_abs = self._bm25_scores(q_tokens)
        sem_abs, meta = self._semantic_scores(effective_query, request_id=request_id)
        self.last_search_meta = meta

        scored: list[tuple[float, dict]] = []
        for idx, doc in enumerate(self.docs):
            cos = self._ngram_cosine_score(q_ngrams, self._doc_ngrams[idx])
            lex = bm25_abs[idx]
            if sem_abs is not None:
                raw = 0.45 * lex + 0.15 * cos + 0.40 * sem_abs[idx]
            else:
                raw = 0.72 * lex + 0.28 * cos
            if intent_explicit and raw >= 0.12 and doc["category"] == intent:
                raw = min(1.0, raw + 0.10)
            if raw >= min_score:
                scored.append((round(raw, 3), doc))

        scored.sort(key=lambda item: item[0], reverse=True)
        hits = [
            KnowledgeHit(
                doc_id=doc["doc_id"],
                category=doc["category"],
                title=doc["title"],
                snippet=doc["content"],
                analogy=doc.get("analogy", ""),
                score=sc,
                law_number=doc.get("law_number"),
            )
            for sc, doc in scored[:top_k]
        ]

        if override_intent is None and not intent_explicit and hits and hits[0].score >= ABS_INTENT_REFINE_THRESHOLD:
            intent = hits[0].category

        if intent == "motivation" and not hits:
            mot_doc = next((d for d in self.docs if d["category"] == "motivation"), None)
            if mot_doc is not None:
                hits = [
                    KnowledgeHit(
                        doc_id=mot_doc["doc_id"],
                        category=mot_doc["category"],
                        title=mot_doc["title"],
                        snippet=mot_doc["content"],
                        analogy=mot_doc.get("analogy", ""),
                        score=0.25,
                        law_number=mot_doc.get("law_number"),
                    )
                ]

        return intent, hits, meta

    def search(
        self,
        query: str,
        top_k: int = 3,
        min_score: float = 0.20,
        request_id: str = "search",
        override_intent: str | None = None,
        search_query: str | None = None,
    ) -> tuple[str, list[KnowledgeHit]]:
        intent, hits, _ = self.search_with_meta(
            query,
            top_k=top_k,
            min_score=min_score,
            request_id=request_id,
            override_intent=override_intent,
            search_query=search_query,
        )
        return intent, hits
