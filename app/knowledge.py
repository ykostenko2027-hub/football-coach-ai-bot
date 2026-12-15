from collections import Counter
import hashlib
import json
import math
from pathlib import Path
import re
import sqlite3
from app.embeddings import GeminiEmbeddingClient, cosine_similarity
from app.models import KnowledgeHit
from app.text_utils import extract_minutes

SEED_FILE = Path(__file__).resolve().parent / "kb_seed.json"
EMBEDDINGS_FILE = Path(__file__).resolve().parent / "kb_embeddings.json"

SLANG_MAP = (
    (re.compile(r"(?<!\w)шведк\w*", re.IGNORECASE), "зовнішня частина стопи прийом пас"),
    (re.compile(r"(?<!\w)(?:щічк|щечк)\w*", re.IGNORECASE), "внутрішня сторона стопи пас удар"),
    (re.compile(r"(?<!\w)(?:мнєч|мяч)\w*", re.IGNORECASE), "м'яч"),
    (re.compile(r"(?<!\w)(?:поза\s+грою|вне\s+игры|офсайт\w*)", re.IGNORECASE), "офсайд правило 11"),
    (re.compile(r"(?<!\w)рукой(?!\w)", re.IGNORECASE), "рукою рука правило 12"),
    (re.compile(r"(?<!\w)(?:пенальти|пеналь|11-метров\w*|з\s+точки|на\s+точку)", re.IGNORECASE), "пенальті правило 14 одинадцятиметровий"),
    (re.compile(r"(?<!\w)(?:гірчичник|горчичник)\w*", re.IGNORECASE), "жовта картка фол правило 12"),
    (re.compile(r"(?<!\w)удален\w*", re.IGNORECASE), "вилучення червона картка правило 12"),
    (re.compile(r"(?<!\w)красн\w*\s+карточ\w*", re.IGNORECASE), "червона картка вилучення правило 12"),
    (re.compile(r"(?<!\w)(?:вратар|кіпер|кипер)\w*", re.IGNORECASE), "воротар"),
    (re.compile(r"(?<!\w)защитник\w*", re.IGNORECASE), "захисник оборона відбір"),
    (re.compile(r"(?<!\w)полузащитник\w*", re.IGNORECASE), "півзахисник сканування центр поля"),
    (re.compile(r"(?<!\w)опорник\w*", re.IGNORECASE), "півзахисник сканування перекриття"),
    (re.compile(r"(?<!\w)нападающ\w*", re.IGNORECASE), "нападник форвард пресинг відкривання"),
    (re.compile(r"(?<!\w)бутылк\w*", re.IGNORECASE), "пляшки фішки конуси дриблінг"),
    (re.compile(r"(?<!\w)стен(?:а|у|е|ой)(?!\w)", re.IGNORECASE), "стіна перший дотик передача"),
    (re.compile(r"(?<!\w)(?:відскік|отскок)\w*", re.IGNORECASE), "відскок рикошет"),
    (re.compile(r"(?<!\w)перекладин\w*", re.IGNORECASE), "поперечина штанга"),
    (re.compile(r"(?<!\w)стойк\w*", re.IGNORECASE), "стійка штанга"),
    (re.compile(r"(?<!\w)углов\w*", re.IGNORECASE), "кутовий правило 17"),
    (re.compile(r"(?<!\w)свободн\w*\s+удар\w*", re.IGNORECASE), "вільний удар правило 13"),
    (re.compile(r"(?<!\w)судь\w*", re.IGNORECASE), "суддя арбітр"),
)

STEM_SUFFIXES = (
    "ування",
    "ювання",
    "ання",
    "яння",
    "ення",
    "іння",
    "итися",
    "атися",
    "ятися",
    "еться",
    "ються",
    "аться",
    "ського",
    "ському",
    "ською",
    "ський",
    "ських",
    "ським",
    "ового",
    "овому",
    "овою",
    "овий",
    "ових",
    "овим",
    "ного",
    "ному",
    "ною",
    "ний",
    "них",
    "ним",
    "ого",
    "ому",
    "ими",
    "іми",
    "ами",
    "ями",
    "ові",
    "еві",
    "єві",
    "ити",
    "ати",
    "яти",
    "ути",
    "ети",
    "іти",
    "ать",
    "ять",
    "ить",
    "еть",
    "ють",
    "уть",
    "ів",
    "їв",
    "ей",
    "ою",
    "ею",
    "єю",
    "ам",
    "ям",
    "ом",
    "ем",
    "ах",
    "ях",
    "ий",
    "ій",
    "ой",
    "ую",
    "юю",
    "их",
    "іх",
    "им",
    "ім",
    "ої",
    "еї",
    "ія",
    "ію",
    "ії",
    "ие",
    "ые",
    "ый",
    "а",
    "я",
    "о",
    "е",
    "є",
    "и",
    "і",
    "ї",
    "у",
    "ю",
    "ы",
    "ь",
)

INTENT_PATTERNS: dict[str, tuple[tuple[re.Pattern[str], int], ...]] = {
    "motivation": (
        (re.compile(r"(?<!\w)(?:налаштуй\w*|настрой\w*|мотив\w*|промов\w*|заряд\w*)", re.IGNORECASE), 3),
        (re.compile(r"(?<!\w)(?:клопп\w*|гвардіол\w*|гвардиол\w*|анчелот\w*|лобановськ\w*)", re.IGNORECASE), 3),
        (re.compile(r"(?<!\w)(?:мандраж\w*|нервую\w*|перед\s+грою|перед\s+матчем)", re.IGNORECASE), 2),
    ),
    "rule_explanation": (
        (re.compile(r"(?<!\w)(?:офсайд\w*|офсайт\w*|поза\s+грою|вне\s+игры)(?!\w)", re.IGNORECASE), 4),
        (re.compile(r"(?<!\w)(?:ifab|правил(?:о|а|ам|ами|ах|і|у)?)(?!\w)", re.IGNORECASE), 3),
        (re.compile(r"(?<!\w)(?:var|вар)(?!\w)", re.IGNORECASE), 4),
        (re.compile(r"(?<!\w)(?:гра\s+рукою|гру\s+рукою|рукою|рукой|у\s+руки|в\s+руки)(?!\w)", re.IGNORECASE), 3),
        (re.compile(r"(?<!\w)(?:пенальт\w*|пеналь|одинадцятиметров\w*)(?!\w)", re.IGNORECASE), 3),
        (re.compile(r"(?<!\w)(?:фол\w*|жовт\w*\s+карт\w*|червон\w*\s+карт\w*|гірчичник\w*|горчичник\w*|вилучен\w*|удален\w*|картк\w*|dogso)(?!\w)", re.IGNORECASE), 3),
        (re.compile(r"(?<!\w)(?:судд\w*|арбітр\w*|судь\w*)(?!\w)", re.IGNORECASE), 2),
        (re.compile(r"(?<!\w)(?:аут\w*|вкидан\w*|кутов\w*|углов\w*|від\s+воріт|вільн\w*\s+удар\w*|непрям\w*\s+удар\w*|свободн\w*\s+удар\w*|спірн\w*\s+м['ʼ]?яч\w*|початков\w*\s+удар\w*)(?!\w)", re.IGNORECASE), 3),
        (re.compile(r"(?<!\w)(?:чи\s+зараху\w*|зараху\w*\s+гол|чи\s+можна\s+(?:грати|забити|брати|добивати|приймати))", re.IGNORECASE), 3),
        (re.compile(r"(?<!\w)(?:розмір\w*\s+(?:\S+\s+)?(?:поля|воріт|м['ʼ]?яча)|скільки\s+(?:замін|гравців|таймів|триває)|екіпіруван\w*|щитк\w*|прикрас\w*|сережк\w*|годинник\w*|браслет\w*|ланцюж\w*|каблуч\w*|перстн\w*|пірсинг\w*|компенсован\w*\s+час\w*)(?!\w)", re.IGNORECASE), 4),
        (re.compile(r"(?<!\w)(?:відстан\w*|дистанц\w*|9[\.,]15)\s+(?:\S+\s+){0,3}стінк\w*", re.IGNORECASE), 4),
        (re.compile(r"(?<!\w)стінк\w*\s+(?:\S+\s+){0,3}(?:штрафн\w*|9[\.,]15|метр\w*)", re.IGNORECASE), 4),
        (re.compile(r"(?<!\w)(?:пас\w*|скидк\w*|скинув\w*|віддав\w*|повернув\w*|передач\w*)\s+(?:\S+\s+){0,3}(?:назад|головою|грудьми|коліном|ногою)\s+(?:\S+\s+){0,2}(?:воротар\w*|вратар\w*|кіпер\w*)", re.IGNORECASE), 4),
        (re.compile(r"(?<!\w)(?:воротар\w*|вратар\w*|кіпер\w*)\s+(?:\S+\s+){0,3}(?:взяти|брати|взяв|забрав|торк\w*)\s+(?:\S+\s+){0,2}(?:у\s+руки|в\s+руки|руками)", re.IGNORECASE), 4),
        (re.compile(r"(?<!\w)(?:вийшов\w*|вихід|покинув\w*|перетнув\w*|вилетів\w*)\s+(?:\S+\s+){0,2}(?:межі\s+поля|ліні[юї]|боков\w*|воріт)", re.IGNORECASE), 4),
        (re.compile(r"(?<!\w)м['ʼ]?яч\w*\s+(?:\S+\s+){0,3}(?:у\s+грі|поза\s+грою|за\s+меж\w*\s+поля|вийшов\s+за)", re.IGNORECASE), 4),
        (re.compile(r"(?<!\w)(?:добив\w*|відскок\w*\s+від\s+штанг\w*|відскік\w*\s+від\s+штанг\w*)", re.IGNORECASE), 2),
    ),
    "training": (
        (re.compile(r"(?<!\w)(?:тренув\w*|потренув\w*|трениров\w*|вправ\w*|упражн\w*|руханк\w*|розминк\w*)(?!\w)", re.IGNORECASE), 2),
        (re.compile(r"(?<!\w)(?:стін(?:а|у|и|і|ою)|стен(?:а|у|е|ой)|гараж\w*|фішк\w*|конус\w*|пляшк\w*|бутылк\w*)(?!\w)", re.IGNORECASE), 2),
        (re.compile(r"(?<!\w)(?:дриблінг\w*|перший\s+дотик|шведк\w*|мнєч\w*)(?!\w)", re.IGNORECASE), 2),
        (re.compile(r"(?<!\w)(?:як\s+(?:варто\s+|правильно\s+|краще\s+)?бити|бити\s+штрафн\w*|технік\w*\s+удар\w*|поставити\s+удар|сил[ау]\s+удару|на\s+точність|більше\s+бити)(?!\w)", re.IGNORECASE), 3),
    ),
    "chat": (
        (re.compile(r"(?<!\w)(?:уникнути\s+травм\w*|профілактик\w*\s+травм\w*|избежа\w*\s+травм\w*|без\s+травм\w*|відновит\w*|восстановит\w*|крепатур\w*)(?!\w)", re.IGNORECASE), 4),
        (re.compile(r"(?<!\w)(?:як\s+(?:краще\s+|правильно\s+)?(?:грати|діяти|поводитися|розташовувати)|тактик\w*|проти\s+суперник\w*)(?!\w)", re.IGNORECASE), 3),
        (re.compile(r"(?<!\w)(?:коли\s+(?:матч|грає|наступний)|когда\s+(?:матч|следующий)|який\s+(?:стадіон|зріст)|какой\s+(?:стадион|рост)|хто\s+найкращ\w*)(?!\w)", re.IGNORECASE), 4),
    ),
}

STOP_WORDS = {
    "що", "таке", "такий", "таким", "така", "такі", "як", "який", "яка", "яке", "які",
    "для", "про", "при", "від", "під", "над", "між", "через", "після", "перед",
    "чи", "або", "але", "тоді", "коли", "якщо", "буде", "бути", "це", "той", "ця", "ці",
    "він", "вона", "вони", "його", "її", "їх", "можна", "може", "треба", "потрібно",
    "поясни", "розкажи", "скажи", "підкажи", "простими", "простою", "словами", "слово",
    "новачка", "новачку", "вважається", "футбол", "футболі", "футболу", "футболом",
    "что", "такое", "как", "какой", "можно", "когда", "если", "это", "простыми", "словами",
    "объясни", "расскажи", "новичка", "считается", "футболе", "футбола",
}


def stem_token(tok: str) -> str:
    if len(tok) < 4 or tok.isdigit():
        return tok
    for suffix in STEM_SUFFIXES:
        if tok.endswith(suffix) and len(tok) - len(suffix) >= 3:
            return tok[: -len(suffix)]
    return tok


def normalize_text(text: str) -> str:
    lowered = text.lower()
    extras = [expansion for pattern, expansion in SLANG_MAP if pattern.search(lowered)]
    merged = lowered + (" " + " ".join(extras) if extras else "")
    return re.sub(r"[^\w\s'ʼ-]", " ", merged)


def tokenize(text: str) -> list[str]:
    norm = normalize_text(text)
    tokens: list[str] = []
    for raw in norm.split():
        cleaned = raw.strip("-'ʼ")
        if len(cleaned) < 2 or cleaned in STOP_WORDS:
            continue
        stemmed = stem_token(cleaned)
        if stemmed in STOP_WORDS:
            continue
        tokens.append(stemmed)
        if stemmed != cleaned:
            tokens.append(cleaned)
    return tokens


def char_ngrams(text: str, n: int = 3) -> Counter[str]:
    compact = re.sub(r"\s+", " ", normalize_text(text)).strip()
    padded = f" {compact} "
    if len(padded) < n:
        return Counter([padded]) if padded else Counter()
    return Counter(padded[i : i + n] for i in range(len(padded) - n + 1))


def detect_intent(text: str) -> str:
    scores = {"training": 0, "rule_explanation": 0, "motivation": 0, "chat": 1}
    if extract_minutes(text) is not None:
        scores["training"] += 3
    for intent, rules in INTENT_PATTERNS.items():
        for pattern, weight in rules:
            if pattern.search(text):
                scores[intent] += weight
    return max(scores.items(), key=lambda item: item[1])[0]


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
        embedder: GeminiEmbeddingClient | None = None,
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
        max_s = max(scores) if scores else 0.0
        return [s / max_s if max_s > 0 else 0.0 for s in scores]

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

    def _semantic_scores(self, query: str) -> list[float] | None:
        if self.embedder is None or not any(self._doc_vectors):
            return None
        q_vec = self.embedder.embed_query(query)
        if not q_vec:
            return None
        raw_sims = [
            cosine_similarity(q_vec, d_vec) if d_vec else 0.0
            for d_vec in self._doc_vectors
        ]
        max_s = max(raw_sims) if raw_sims else 0.0
        min_s = min(raw_sims) if raw_sims else 0.0
        if max_s <= 0.45 or max_s - min_s < 1e-6:
            return None
        strength = min(1.0, max(0.0, (max_s - 0.45) / 0.35))
        return [round(((s - min_s) / (max_s - min_s)) * strength, 4) for s in raw_sims]

    def search(
        self,
        query: str,
        top_k: int = 3,
        min_score: float = 0.16,
    ) -> tuple[str, list[KnowledgeHit]]:
        intent = detect_intent(query)
        q_tokens = tokenize(query)
        q_ngrams = char_ngrams(query)
        bm25_norm = self._bm25_scores(q_tokens)
        sem_norm = self._semantic_scores(query)

        scored: list[tuple[float, dict]] = []
        for idx, doc in enumerate(self.docs):
            cos = self._ngram_cosine_score(q_ngrams, self._doc_ngrams[idx])
            lex = bm25_norm[idx]
            if sem_norm is not None:
                raw = 0.40 * lex + 0.20 * cos + 0.40 * sem_norm[idx]
            else:
                raw = 0.62 * lex + 0.38 * cos
            if raw > 0.06 and doc["category"] == intent:
                raw = min(1.0, raw + 0.16)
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
        return intent, hits
