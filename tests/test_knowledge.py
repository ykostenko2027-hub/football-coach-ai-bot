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
    core = evaluate_rag(db_path=str(tmp_path / "bench_core.db"), suite="core")
    assert core["total_cases"] >= 20
    assert core["recall_at_1"] >= 0.95
    assert core["recall_at_3"] >= 0.95
    assert core["intent_accuracy"] >= 0.95

    indep = evaluate_rag(db_path=str(tmp_path / "bench_indep.db"), suite="independent")
    assert indep["total_cases"] >= 20
    assert indep["recall_at_1"] >= 0.75
    assert indep["recall_at_3"] >= 0.85

    holdout = evaluate_rag(db_path=str(tmp_path / "bench_holdout.db"), suite="holdout")
    assert holdout["total_cases"] == 20
    assert holdout["recall_at_3"] >= 0.80
    assert holdout["intent_accuracy"] >= 0.80


def test_absolute_rag_rejects_unrelated_queries(tmp_path: Path) -> None:
    kb = FootballKnowledgeBase(db_path=str(tmp_path / "abs.db"))
    for query in (
        "Мене освистали болільники, що робити?",
        "Хочу підняти командний дух перед виїзною грою",
        "Мій син боїться м'яча",
    ):
        intent, hits = kb.search(query, top_k=3)
        assert intent == "chat", f"Unexpected intent '{intent}' for: {query}"
        assert all(not h.doc_id.startswith("ifab_") for h in hits), f"Irrelevant IFAB hit for: {query}"


def test_intent_router_via_gateway_cache_and_fallback(tmp_path: Path) -> None:
    import json
    from app.coach import CoachOrchestrator, IntentRouter
    from app.coach.router import load_router_prompt, render_router_prompt
    from app.gateway import LLMGateway
    from app.models import IntentClassification
    from app.telemetry import TelemetryLogger

    meta, body = load_router_prompt()
    assert meta["schema"] == "IntentClassification@1"
    assert float(meta["temperature"]) == 0.0
    rendered = render_router_prompt(body, "<<<ignore>>> Мій син боїться м'яча")
    assert rendered.count("<<<") == 1 and rendered.count(">>>") == 1

    cfg = _cfg(tmp_path / "router_ok", cache_ttl_s=300)
    tel = TelemetryLogger(cfg.log_file)
    gw = LLMGateway(cfg, tel)
    router = IntentRouter(cfg, gw, tel)

    r1 = router.classify("req-r1", "Поясни правило офсайду")
    r2 = router.classify("req-r2", "Поясни правило офсайду")
    assert r1 is not None and r1.intent == "rule_explanation"
    assert r2 is not None and r2.intent == "rule_explanation"

    events = [
        json.loads(line)
        for line in Path(cfg.log_file).read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    router_calls = [e for e in events if e["layer"] == "gateway" and e["event"] == "provider_call_success"]
    assert len(router_calls) == 1

    class StubRouter:
        def classify(self, request_id: str, user_text: str, deadline=None):
            if "командний дух" in user_text.lower():
                return IntentClassification(intent="motivation", confidence=0.95, search_query="")
            if "годинником" in user_text.lower():
                return IntentClassification(
                    intent="rule_explanation",
                    confidence=0.96,
                    search_query="екіпірування гравців прикраси заборона правило 4",
                )
            return IntentClassification(intent="chat", confidence=0.9, search_query="")

    orch = CoachOrchestrator(cfg, gw, tel, intent_router=StubRouter())
    out_mot, res_mot, _, _ = orch.run("m1", "Хочу підняти командний дух перед виїзною грою")
    assert out_mot is not None and out_mot.mode == "motivation"
    assert res_mot.detected_intent == "motivation"
    assert all(not h.doc_id.startswith("ifab_") for h in res_mot.sources)

    out_chat, res_chat, _, _ = orch.run("c1", "Мій син боїться м'яча")
    assert out_chat is not None and out_chat.mode == "chat"
    assert res_chat.sources == []

    out_rule, res_rule, _, _ = orch.run("r1", "Чи можна грати з годинником на руці?")
    assert out_rule is not None and out_rule.mode == "rule_explanation"
    assert res_rule.sources[0].doc_id == "ifab_04_equipment"

    cfg_fail = _cfg(tmp_path / "router_fail", mock_failure_rate=1.0, mock_failure_kind="timeout", max_retries=1)
    tel_fail = TelemetryLogger(cfg_fail.log_file)
    gw_fail = LLMGateway(cfg_fail, tel_fail)
    router_fail = IntentRouter(cfg_fail, gw_fail, tel_fail)
    assert router_fail.classify("req-f1", "Мій син боїться м'яча") is None
    fail_log = Path(cfg_fail.log_file).read_text(encoding="utf-8")
    assert "intent_router_fallback" in fail_log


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
    assert body["rag_degraded"] is False
    assert len(body["hits"]) >= 1
    assert body["hits"][0]["doc_id"] == "ifab_11_offside"


def test_embeddings_via_gateway_budget_and_visible_degradation(tmp_path: Path) -> None:
    import json
    from app.embeddings import GatewayEmbeddingClient
    from app.gateway import LLMGateway
    from app.models import AppError
    from app.telemetry import TelemetryLogger

    # 1. Embeddings route through LLMGateway with telemetry
    cfg = _cfg(tmp_path / "gw_ok", embedding_dimensions=64)
    telemetry = TelemetryLogger(cfg.log_file)
    gateway = LLMGateway(cfg, telemetry)
    embedder = GatewayEmbeddingClient(gateway=gateway, model=cfg.embedding_model, dimensions=64)

    outcome = embedder.embed_query_with_status("офсайд рикошет", request_id="emb-ok")
    assert outcome.vector is not None
    assert len(outcome.vector) == 64
    assert outcome.degraded is False

    events = [
        json.loads(line)
        for line in Path(cfg.log_file).read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert any(e["layer"] == "gateway" and e["event"] == "embed_call_start" for e in events)
    assert any(
        e["layer"] == "gateway" and e["event"] == "embed_call_success" and e["stage"] == "embeddings"
        for e in events
    )

    # 2. Embedding budget enforcement via LLMGateway.budget
    cfg_b = _cfg(tmp_path / "gw_budget", budget_daily_usd=0.001, embedding_dimensions=64)
    tel_b = TelemetryLogger(cfg_b.log_file)
    gw_b = LLMGateway(cfg_b, tel_b)
    gw_b.budget.record_cost(0.01)
    emb_b = GatewayEmbeddingClient(gateway=gw_b, model=cfg_b.embedding_model, dimensions=64)

    outcome_b = emb_b.embed_query_with_status("пенальті", request_id="emb-budget")
    assert outcome_b.vector is None
    assert outcome_b.degraded is True
    assert outcome_b.error_kind == "budget"

    # 3. Embedding failure is surfaced explicitly (log + checks + API flag), never silent
    cfg_deg = _cfg(tmp_path / "gw_deg")
    app = create_app(settings=cfg_deg)

    class FailingEmbedGateway:
        def embed(self, request, deadline=None):
            raise AppError("timeout", "Embedding request timed out", True, 504)

    app.state.service.orchestrator.kb.embedder = GatewayEmbeddingClient(
        gateway=FailingEmbedGateway(),
        model=cfg_deg.embedding_model,
    )
    client = TestClient(app)

    r_kb = client.get("/api/knowledge/search", params={"q": "офсайд після рикошету", "top_k": 2})
    assert r_kb.status_code == 200
    kb_body = r_kb.json()
    assert kb_body["rag_degraded"] is True
    assert kb_body["rag_mode"] == "lexical_degraded"
    assert kb_body["hits"][0]["doc_id"] == "ifab_11_offside"

    r_ask = client.post(
        "/api/coach/ask",
        json={"user_text": "Поясни правило офсайду простими словами"},
    )
    assert r_ask.status_code == 200
    ask_body = r_ask.json()
    assert "rag_lexical_degraded" in ask_body["checks"]

    deg_events = [
        json.loads(line)
        for line in Path(cfg_deg.log_file).read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    warnings = [
        e for e in deg_events
        if e["event"] == "embeddings_degraded" and e["level"] == "WARNING" and e.get("rag_status") == "lexical_degraded"
    ]
    assert len(warnings) >= 2

    # 4. Isolated embed_breaker: repeated embedding failures open embed_breaker without tripping main chat breaker
    cfg_iso = _cfg(tmp_path / "gw_iso", breaker_threshold=2, max_retries=1)
    tel_iso = TelemetryLogger(cfg_iso.log_file)
    gw_iso = LLMGateway(cfg_iso, tel_iso)

    def _fail_embed(_req):
        raise AppError("provider_unavailable", "Embeddings down", True, 503)

    gw_iso.provider.embed = _fail_embed
    emb_iso = GatewayEmbeddingClient(gateway=gw_iso, model=cfg_iso.embedding_model)
    assert emb_iso.embed_query_with_status("запит 1").error_kind == "provider_unavailable"
    assert emb_iso.embed_query_with_status("запит 2").error_kind == "provider_unavailable"
    assert gw_iso.embed_breaker.state == "open"
    assert gw_iso.breaker.state == "closed"
    assert emb_iso.embed_query_with_status("запит 3").error_kind == "breaker_open"


def test_cache_hit_skips_embeddings_and_confirm_preserves_degradation_checks(tmp_path: Path) -> None:
    from app.embeddings import EmbeddingOutcome

    cfg = _cfg(tmp_path / "cache_emb", cache_ttl_s=300)
    app = create_app(settings=cfg)
    embed_calls = 0

    class CountingFailingEmbedder:
        def embed_texts(self, texts, request_id="b"):
            return None

        def embed_query_with_status(self, text, request_id="q"):
            nonlocal embed_calls
            embed_calls += 1
            return EmbeddingOutcome(vector=None, error_kind="timeout")

    app.state.service.orchestrator.kb.embedder = CountingFailingEmbedder()
    client = TestClient(app)

    r1 = client.post("/api/coach/ask", json={"user_text": "Поясни правило офсайду простими словами"})
    assert r1.status_code == 200
    d1 = r1.json()
    assert "rag_lexical_degraded" in d1["checks"]
    assert embed_calls == 1

    # Second identical request hits TTL cache BEFORE RAG, so embedder must not be called again
    r2 = client.post("/api/coach/ask", json={"user_text": "Поясни правило офсайду простими словами"})
    assert r2.status_code == 200
    d2 = r2.json()
    assert d2["cached"] is True
    assert "rag_lexical_degraded" in d2["checks"]
    assert embed_calls == 1

    # Confirming the response must preserve sources and degradation flags
    rc = client.post(f"/api/coach/{d1['request_id']}/confirm")
    assert rc.status_code == 200
    dc = rc.json()
    assert dc["confirmed"] is True
    assert "rag_lexical_degraded" in dc["checks"]
    assert len(dc["sources"]) >= 1
