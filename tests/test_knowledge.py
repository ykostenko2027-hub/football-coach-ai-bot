from pathlib import Path
import sqlite3
from fastapi.testclient import TestClient
from app.knowledge import FootballKnowledgeBase, detect_intent
from app.main import create_app
from app.settings import Settings
from eval.rag_eval import evaluate_rag


def _cfg(tmp_path: Path, **kw) -> Settings:
    data = {
        "llm_provider": "mock",
        "db_path": str(tmp_path / "kb_test.db"),
        "log_file": str(tmp_path / "kb_test.log"),
        "recordings_dir": str(tmp_path / "rec"),
        "app_version": "test",
    }
    data.update(kw)
    return Settings(**data)


def test_sqlite_kb_table_synced(tmp_path: Path) -> None:
    db_file = str(tmp_path / "kb.db")
    kb = FootballKnowledgeBase(db_path=db_file)
    assert kb.count() >= 28
    assert kb.ifab_law_numbers() == list(range(1, 18))
    stats = kb.vector_stats()
    assert stats["indexed_vectors"] == kb.count()
    assert stats["ifab_laws_covered"] == 17
    conn = sqlite3.connect(db_file)
    try:
        cnt = conn.execute("SELECT COUNT(*) FROM kb_documents").fetchone()[0]
        vec_cnt = conn.execute(
            "SELECT COUNT(*) FROM kb_documents WHERE length(embedding_json) > 10"
        ).fetchone()[0]
        assert cnt == kb.count()
        assert vec_cnt == kb.count()
    finally:
        conn.close()


def test_intent_detection_and_slang() -> None:
    assert detect_intent("є мнєч і гараж 15 хв на прийом шведкою") == "training"
    assert detect_intent("чи дають гірчичник за зрив атаки у центрі?") == "rule_explanation"
    assert detect_intent("налаштуй на гру в стилі Анчелотті") == "motivation"
    assert detect_intent("як правильно грати опорнику в центрі поля?") == "chat"
    assert detect_intent("Як варто бити штрафний удар на точність?") == "training"
    assert detect_intent("Як уникнути травм на тренуванні з футболу?") == "chat"
    assert detect_intent("Чи зарахують гол після відскоку від штанги, якщо гравець був в офсайді?") == "rule_explanation"


def test_reviewer_hard_rag_cases(tmp_path: Path) -> None:
    kb = FootballKnowledgeBase(db_path=str(tmp_path / "hard.db"))

    intent_fk, hits_fk = kb.search("Як варто бити штрафний удар на точність?", top_k=3)
    assert intent_fk == "training"
    assert hits_fk[0].doc_id == "train_free_kick_technique"
    assert all(h.doc_id != "ifab_12_handball" for h in hits_fk)

    intent_off, hits_off = kb.search(
        "Чи зарахують гол після відскоку від штанги, якщо гравець був в офсайді?",
        top_k=3,
    )
    assert intent_off == "rule_explanation"
    assert hits_off[0].doc_id == "ifab_11_offside"
    assert hits_off[0].law_number == 11

    # n02 lexical ranking must return Law 11 (offside), never Law 6
    intent_n02, hits_n02 = kb.search(
        "Поясни, що таке офсайд у футболі, простими словами як для новачка.",
        top_k=3,
    )
    assert intent_n02 == "rule_explanation"
    assert hits_n02[0].doc_id == "ifab_11_offside"

    # Independent paraphrased questions from teacher review
    intent_watch, hits_watch = kb.search("Чи можна грати з годинником на руці?", top_k=3)
    assert intent_watch == "rule_explanation"
    assert hits_watch[0].doc_id == "ifab_04_equipment"
    assert hits_watch[0].law_number == 4

    intent_head, hits_head = kb.search(
        "Чи можна віддати пас головою воротарю, щоб він взяв у руки?",
        top_k=3,
    )
    assert intent_head == "rule_explanation"
    assert hits_head[0].doc_id == "ifab_12_backpass"

    intent_out, hits_out = kb.search(
        "Коли м'яч вважається таким, що вийшов за межі поля?",
        top_k=3,
    )
    assert intent_out == "rule_explanation"
    assert hits_out[0].doc_id == "ifab_09_ball_in_out"


def test_hybrid_vector_search_and_offline_fallback(tmp_path: Path) -> None:
    class StubEmbedder:
        def __init__(self, target_vec: list[float] | None) -> None:
            self.target_vec = target_vec

        def embed_texts(self, texts: list[str]) -> list[list[float]] | None:
            return None

        def embed_query(self, text: str) -> list[float] | None:
            return self.target_vec

    base_kb = FootballKnowledgeBase(db_path=str(tmp_path / "vec.db"))
    offside_doc = next(d for d in base_kb.docs if d["doc_id"] == "ifab_11_offside")
    assert offside_doc["embedding"] is not None

    vec_kb = FootballKnowledgeBase(
        db_path=str(tmp_path / "vec2.db"),
        embedder=StubEmbedder(offside_doc["embedding"]),
    )
    _, hits = vec_kb.search("спірний момент з офсайдом після штанги", top_k=3)
    assert hits[0].doc_id == "ifab_11_offside"

    fallback_kb = FootballKnowledgeBase(
        db_path=str(tmp_path / "vec3.db"),
        embedder=StubEmbedder(None),
    )
    _, fallback_hits = fallback_kb.search("офсайд після відскоку від штанги", top_k=3)
    assert fallback_hits[0].doc_id == "ifab_11_offside"


def test_rag_benchmark_recall_above_90_percent(tmp_path: Path) -> None:
    report = evaluate_rag(db_path=str(tmp_path / "bench.db"))
    assert report["total_cases"] >= 20
    assert report["recall_at_1"] >= 0.95
    assert report["recall_at_3"] >= 0.95
    assert report["intent_accuracy"] >= 0.95


def test_grounded_rules_and_tactics_in_chat(tmp_path: Path) -> None:
    client = TestClient(create_app(settings=_cfg(tmp_path)))

    r_hand = client.post(
        "/api/coach/ask",
        json={"user_text": "Коли суддя ставить пенальті за гру рукою у штрафному?"},
    ).json()
    assert r_hand["output"]["mode"] == "rule_explanation"
    assert "12" in r_hand["output"]["rule_explanation"]["official_ifab_rule"]
    assert "kb_grounded" in r_hand["checks"]
    assert any(s["doc_id"] == "ifab_12_handball" for s in r_hand["sources"])

    r_pen = client.post(
        "/api/coach/ask",
        json={"user_text": "Гравець пробив пенальті у штангу і сам добив м'яч без дотику воротаря"},
    ).json()
    assert r_pen["output"]["mode"] == "rule_explanation"
    assert "14" in r_pen["output"]["rule_explanation"]["official_ifab_rule"]
    assert any(s["doc_id"] == "ifab_14_penalty" for s in r_pen["sources"])

    r_tac = client.post(
        "/api/coach/ask",
        json={"user_text": "Як правильно діяти центральному захиснику при обороні один в один?"},
    ).json()
    assert r_tac["output"]["mode"] == "chat"
    assert "45" in r_tac["output"]["answer"] or "дистанц" in r_tac["output"]["answer"].lower()
    assert any(s["doc_id"] == "tactics_center_back" for s in r_tac["sources"])


def test_knowledge_search_endpoint(tmp_path: Path) -> None:
    client = TestClient(create_app(settings=_cfg(tmp_path)))
    resp = client.get("/api/knowledge/search", params={"q": "офсайд рикошет", "top_k": 2})
    assert resp.status_code == 200
    body = resp.json()
    assert body["detected_intent"] == "rule_explanation"
    assert len(body["hits"]) >= 1
    assert body["hits"][0]["doc_id"] == "ifab_11_offside"
