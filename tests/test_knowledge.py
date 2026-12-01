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
    assert kb.count() >= 12
    conn = sqlite3.connect(db_file)
    try:
        cnt = conn.execute("SELECT COUNT(*) FROM kb_documents").fetchone()[0]
        assert cnt == kb.count()
    finally:
        conn.close()


def test_intent_detection_and_slang() -> None:
    assert detect_intent("є мнєч і гараж 15 хв на прийом шведкою") == "training"
    assert detect_intent("чи дають гірчичник за зрив атаки у центрі?") == "rule_explanation"
    assert detect_intent("налаштуй на гру в стилі Анчелотті") == "motivation"
    assert detect_intent("як правильно грати опорнику в центрі поля?") == "chat"


def test_rag_benchmark_recall_above_90_percent(tmp_path: Path) -> None:
    report = evaluate_rag(db_path=str(tmp_path / "bench.db"))
    assert report["recall_at_3"] >= 0.9
    assert report["intent_accuracy"] >= 0.9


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
