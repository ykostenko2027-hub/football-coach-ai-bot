from collections import Counter
import json
import math
from pathlib import Path
import re
import sqlite3
from app.models import KnowledgeHit

SEED_FILE = Path(__file__).resolve().parent / "kb_seed.json"

SLANG_MAP = {
    "шведк": "зовнішня частина стопи прийом пас",
    "щічк": "внутрішня сторона стопи пас удар",
    "щечк": "внутрішня сторона стопи пас удар",
    "мнєч": "м'яч",
    "мяч": "м'яч",
    "поза грою": "офсайд правило 11",
    "вне игры": "офсайд правило 11",
    "офсайт": "офсайд правило 11",
    "рукой": "рукою рука правило 12",
    "пенальти": "пенальті правило 14 одинадцятиметровий",
    "пеналь": "пенальті правило 14",
    "точк": "пенальті правило 14",
    "гірчичник": "жовта картка фол правило 12",
    "горчичник": "жовта картка фол правило 12",
    "удален": "вилучення червона картка правило 12",
    "червон": "червона картка вилучення правило 12",
    "красн": "червона картка вилучення правило 12",
    "вратар": "воротар пас назад лінія",
    "кіпер": "воротар",
    "кипер": "воротар",
    "защитник": "захисник оборона відбір",
    "полузащитник": "півзахисник сканування центр поля",
    "опорник": "півзахисник сканування перекриття",
    "нападающ": "нападник форвард пресинг відкривання",
    "бутылк": "пляшки фішки конуси дриблінг",
    "стена": "стіна перший дотик передача",
    "стенк": "стіна перший дотик передача",
}

INTENT_RULES = {
    "motivation": (
        "налаштуй",
        "настрой",
        "мотив",
        "клопп",
        "гвардіол",
        "гвардиол",
        "анчелот",
        "лобановськ",
        "промов",
        "мандраж",
        "нервую",
        "перед грою",
        "перед матчем",
    ),
    "rule_explanation": (
        "офсайд",
        "поза грою",
        "вне игры",
        "правило",
        "правила",
        "правилам",
        "ifab",
        "рукою",
        "рукой",
        "у руки",
        "в руки",
        "пенальт",
        "фол",
        "жовт",
        "червон",
        "картк",
        "судд",
        "арбітр",
        "судья",
        "аут",
        "вкидан",
        "кутов",
        "від воріт",
        "вільний удар",
        "вар",
        "var",
        "штанга",
        "добиван",
    ),
    "training": (
        "тренув",
        "потренув",
        "трениров",
        "вправ",
        "упражн",
        "руханк",
        "розминк",
        "хвилин",
        "минут",
        "стін",
        "стен",
        "гараж",
        "фішк",
        "конус",
        "пляшк",
        "бутылк",
        "дриблінг",
        "перший дотик",
        "шведк",
    ),
}


def normalize_text(text: str) -> str:
    lowered = text.lower()
    extras = [expansion for key, expansion in SLANG_MAP.items() if key in lowered]
    merged = lowered + (" " + " ".join(extras) if extras else "")
    return re.sub(r"[^\w\s'ʼ-]", " ", merged)


def tokenize(text: str) -> list[str]:
    norm = normalize_text(text)
    return [tok for tok in norm.split() if len(tok) >= 2]


def char_ngrams(text: str, n: int = 3) -> Counter[str]:
    compact = re.sub(r"\s+", " ", normalize_text(text)).strip()
    padded = f" {compact} "
    if len(padded) < n:
        return Counter([padded]) if padded else Counter()
    return Counter(padded[i : i + n] for i in range(len(padded) - n + 1))


def detect_intent(text: str) -> str:
    t = normalize_text(text)
    scores = {"training": 0, "rule_explanation": 0, "motivation": 0, "chat": 1}
    if re.search(r"(\d{1,2})\s*(?:хв|хвилин|мин)", t) or re.search(r"(?:хв|хвилин)\w*\s*(\d{1,2})", t):
        scores["training"] += 3
    for intent, markers in INTENT_RULES.items():
        for m in markers:
            if m in t:
                scores[intent] += 2
    return max(scores.items(), key=lambda item: item[1])[0]


class FootballKnowledgeBase:
    def __init__(self, db_path: str = ":memory:", seed_path: Path = SEED_FILE) -> None:
        self.db_path = db_path
        self.seed_path = seed_path
        self.docs: list[dict] = []
        self._doc_tokens: list[list[str]] = []
        self._doc_freqs: Counter[str] = Counter()
        self._avgdl: float = 1.0
        self._doc_ngrams: list[Counter[str]] = []
        self._ngram_idf: dict[str, float] = {}
        self._load_and_index()

    def _sync_sqlite(self, raw_docs: list[dict]) -> list[dict]:
        if self.db_path != ":memory:":
            parent = Path(self.db_path).parent
            if parent:
                parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.db_path, check_same_thread=False)
        try:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS kb_documents (
                    doc_id TEXT PRIMARY KEY,
                    category TEXT NOT NULL,
                    title TEXT NOT NULL,
                    keywords_json TEXT NOT NULL,
                    content TEXT NOT NULL,
                    analogy TEXT NOT NULL
                )
                """
            )
            for d in raw_docs:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO kb_documents (
                        doc_id, category, title, keywords_json, content, analogy
                    ) VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        d["doc_id"],
                        d["category"],
                        d["title"],
                        json.dumps(d.get("keywords", []), ensure_ascii=False),
                        d["content"],
                        d.get("analogy", ""),
                    ),
                )
            conn.commit()
            rows = conn.execute(
                "SELECT doc_id, category, title, keywords_json, content, analogy FROM kb_documents"
            ).fetchall()
            return [
                {
                    "doc_id": r[0],
                    "category": r[1],
                    "title": r[2],
                    "keywords": json.loads(r[3]),
                    "content": r[4],
                    "analogy": r[5],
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
        ngram_df: Counter[str] = Counter()

        for d in self.docs:
            full_text = f"{d['title']} {' '.join(d['keywords'])} {d['content']} {d['analogy']}"
            toks = tokenize(full_text)
            self._doc_tokens.append(toks)
            for tok in set(toks):
                self._doc_freqs[tok] += 1
            ngs = char_ngrams(full_text)
            self._doc_ngrams.append(ngs)
            for ng in ngs:
                ngram_df[ng] += 1

        self._avgdl = sum(len(t) for t in self._doc_tokens) / n_docs
        self._ngram_idf = {
            ng: math.log((n_docs + 1) / (df + 1)) + 1.0 for ng, df in ngram_df.items()
        }

    def count(self) -> int:
        return len(self.docs)

    def _bm25_scores(self, q_tokens: list[str]) -> list[float]:
        n_docs = len(self.docs)
        if not q_tokens or n_docs == 0:
            return [0.0] * n_docs
        k1, b = 1.5, 0.75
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

        scored: list[tuple[float, dict]] = []
        for idx, doc in enumerate(self.docs):
            cos = self._ngram_cosine_score(q_ngrams, self._doc_ngrams[idx])
            lex = bm25_norm[idx]
            raw = 0.55 * lex + 0.45 * cos
            if raw > 0.06 and doc["category"] == intent:
                raw = min(1.0, raw + 0.18)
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
            )
            for sc, doc in scored[:top_k]
        ]
        return intent, hits
