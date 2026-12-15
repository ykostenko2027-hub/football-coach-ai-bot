import json
from pathlib import Path
from fastapi.testclient import TestClient
from app.main import create_app
from app.settings import Settings
from eval.analyze import analyze_log_file


def _cfg(tmp_path: Path, **kw) -> Settings:
    base = {
        "llm_provider": "mock",
        "db_path": str(tmp_path / "app.db"),
        "log_file": str(tmp_path / "app.log"),
        "recordings_dir": str(tmp_path / "rec"),
        "app_version": "test",
    }
    base.update(kw)
    return Settings(**base)


def test_ui_config_and_full_e2e_flow(tmp_path: Path) -> None:
    client = TestClient(create_app(settings=_cfg(tmp_path)))

    ui = client.get("/api/ui-config")
    assert ui.status_code == 200
    assert ui.json()["min_length"] == 2
    assert ui.json()["max_length"] == 1000

    headers = {"Idempotency-Key": "idem-123", "X-Request-ID": "req-e2e-01"}
    r1 = client.post(
        "/api/coach/ask",
        json={"user_text": "Маю м'яч, стіну і 15 хвилин на перший дотик"},
        headers=headers,
    )
    assert r1.status_code == 200
    assert r1.headers["X-Request-ID"] == "req-e2e-01"
    d1 = r1.json()
    rid = d1["request_id"]
    assert rid == "req-e2e-01"
    assert d1["provider_kind"] == "mock"
    assert "time_balance_verified" in d1["checks"]

    r_dup = client.post(
        "/api/coach/ask",
        json={"user_text": "Маю м'яч, стіну і 15 хвилин на перший дотик"},
        headers={"Idempotency-Key": "idem-123"},
    )
    assert r_dup.status_code == 200
    assert r_dup.json()["request_id"] == rid

    edited_output = d1["output"]
    edited_output["workout_plan"]["title"] = "Мій план біля стіни"
    r_edit = client.patch(f"/api/coach/{rid}", json={"output": edited_output})
    assert r_edit.status_code == 200
    assert r_edit.json()["edited"] is True
    assert r_edit.json()["output"]["workout_plan"]["title"] == "Мій план біля стіни"

    r_conf1 = client.post(f"/api/coach/{rid}/confirm")
    r_conf2 = client.post(f"/api/coach/{rid}/confirm")
    assert r_conf1.status_code == 200 and r_conf1.json()["confirmed"] is True
    assert r_conf2.status_code == 200 and r_conf2.json()["confirmed"] is True

    hist = client.get("/api/history").json()
    assert len(hist) == 1
    assert hist[0]["confirmed"] is True
    assert hist[0]["edited_json"] is not None


def test_xss_payload_and_422_fields(tmp_path: Path) -> None:
    client = TestClient(create_app(settings=_cfg(tmp_path)))
    bad = client.post("/api/coach/ask", json={"user_text": "а"})
    assert bad.status_code == 422
    assert bad.json()["error"]["fields"][0]["field"] == "user_text"

    xss = client.post(
        "/api/coach/ask",
        json={"user_text": "<img src=x onerror=alert(1)> поясни правило офсайду"},
    )
    assert xss.status_code == 200
    assert xss.json()["output"]["mode"] == "rule_explanation"


def test_cache_hit_and_bypass(tmp_path: Path) -> None:
    client = TestClient(create_app(settings=_cfg(tmp_path, cache_ttl_s=300)))
    payload = {"user_text": "Маю м'яч, стіну і 15 хвилин на перший дотик"}

    first = client.post("/api/coach/ask", json=payload).json()
    assert first["cached"] is False
    assert first["provider_kind"] == "mock"

    second = client.post("/api/coach/ask", json=payload).json()
    assert second["cached"] is True
    assert second["provider_kind"] == "cache"

    third = client.post(
        "/api/coach/ask",
        json={**payload, "bypass_cache": True},
    ).json()
    assert third["cached"] is False
    assert third["provider_kind"] == "mock"


def test_non_retryable_does_not_open_breaker(tmp_path: Path) -> None:
    s = _cfg(
        tmp_path,
        mock_failure_rate=1.0,
        mock_failure_kind="auth",
        breaker_threshold=1,
        max_retries=3,
    )
    client = TestClient(create_app(settings=s))
    r = client.post("/api/coach/ask", json={"user_text": "Маю м'яч і 15 хвилин на пас"})
    assert r.status_code == 401
    assert r.json()["error"]["kind"] == "auth"
    assert r.json()["error"]["retryable"] is False
    assert client.get("/api/health").json()["breaker"] == "closed"


def test_circuit_breaker_opens_and_shows_in_health(tmp_path: Path) -> None:
    s = _cfg(
        tmp_path,
        mock_failure_rate=1.0,
        mock_failure_kind="unavailable",
        breaker_threshold=2,
        max_retries=1,
    )
    client = TestClient(create_app(settings=s))
    q = {"user_text": "Маю м'яч і 15 хвилин на тренування"}

    r1 = client.post("/api/coach/ask", json=q)
    r2 = client.post("/api/coach/ask", json=q)
    assert r1.status_code == 503 and r2.status_code == 503

    health = client.get("/api/health").json()
    assert health["breaker"] == "open"
    assert health["status"] == "degraded"
    assert health["extra"]["embed_breaker"] == "closed"
    # HEAD /api/health must reflect real degraded state (503), not fake 200
    assert client.head("/api/health").status_code == 503

    r3 = client.post("/api/coach/ask", json=q)
    assert r3.status_code == 503
    assert r3.json()["error"]["kind"] == "breaker_open"
    assert "Retry-After" in r3.headers


def test_retries_within_single_request_count_once_for_breaker(tmp_path: Path) -> None:
    s = _cfg(
        tmp_path,
        mock_failure_rate=1.0,
        mock_failure_kind="unavailable",
        breaker_threshold=2,
        max_retries=3,
    )
    client = TestClient(create_app(settings=s))
    q = {"user_text": "Маю м'яч і 15 хвилин на тренування"}

    r1 = client.post("/api/coach/ask", json=q)
    assert r1.status_code == 503
    # 3 retries inside 1 request must count as 1 breaker failure, not 3
    assert client.get("/api/health").json()["breaker"] == "closed"

    r2 = client.post("/api/coach/ask", json=q)
    assert r2.status_code == 503
    assert client.get("/api/health").json()["breaker"] == "open"


def test_graceful_degradation_ai_disabled_and_fallback(tmp_path: Path) -> None:
    c_off = TestClient(create_app(settings=_cfg(tmp_path, ai_enabled=False)))
    r_off = c_off.post("/api/coach/ask", json={"user_text": "Маю м'яч і 15 хвилин на пас"})
    assert r_off.status_code == 200
    assert r_off.json()["provider_kind"] == "degraded"

    c_fb = TestClient(
        create_app(
            settings=_cfg(
                tmp_path,
                fallback_enabled=True,
                mock_failure_rate=1.0,
                mock_failure_kind="timeout",
                max_retries=1,
            )
        )
    )
    r_fb = c_fb.post("/api/coach/ask", json={"user_text": "Маю м'яч і 20 хвилин на дриблінг"})
    assert r_fb.status_code == 200
    assert r_fb.json()["provider_kind"] == "fallback"
    assert r_fb.json()["output"]["workout_plan"]["total_minutes"] == 20


def test_client_rate_limit_429_and_retry_after(tmp_path: Path) -> None:
    client = TestClient(create_app(settings=_cfg(tmp_path, rate_limit_per_min=2)))
    q = {"user_text": "Маю м'яч і 15 хвилин на техніку"}
    assert client.post("/api/coach/ask", json=q).status_code == 200
    assert client.post("/api/coach/ask", json=q).status_code == 200
    r3 = client.post("/api/coach/ask", json=q)
    assert r3.status_code == 429
    assert r3.json()["error"]["kind"] == "client_rate_limit"
    assert r3.headers.get("Retry-After") == "15"


def test_log_whitelist_no_pii_and_analyzer(tmp_path: Path) -> None:
    secret = "sk-SUPERSECRETKEY999999"
    pii_text = "Мене звати Іван Петренко +380501112233 маю м'яч і 15 хвилин"
    s = _cfg(tmp_path, llm_api_key=secret)
    client = TestClient(create_app(settings=s))
    client.post("/api/coach/ask", json={"user_text": pii_text})
    client.post("/api/coach/ask", json={"user_text": pii_text})

    raw_log = Path(s.log_file).read_text(encoding="utf-8")
    assert secret not in raw_log
    assert "Іван Петренко" not in raw_log
    assert "+380501112233" not in raw_log

    report = analyze_log_file(s.log_file)
    assert report["total_events"] > 0
    assert report["cache_hits"] == 1
    assert "controller" in report["stages_ms"]


def test_thread_safe_budget_and_bounded_idempotency(tmp_path: Path) -> None:
    from concurrent.futures import ThreadPoolExecutor
    from app.budget import BudgetTracker

    tracker = BudgetTracker(limit_usd=10.0, storage_file=str(tmp_path / "conc_budget.json"))

    def _add(_: int) -> None:
        tracker.record_cost(0.01)

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(_add, range(20)))
    assert abs(tracker.get_spent() - 0.20) < 1e-6

    app = create_app(settings=_cfg(tmp_path / "idem", rate_limit_per_min=1000))
    svc = app.state.service
    from app.models import CoachRequest

    for idx in range(510):
        svc.handle_ask(
            CoachRequest(user_text="офсайд?"),
            client_id=f"c-{idx}",
            idempotency_key=f"k-{idx}",
        )
    assert len(svc._idempotency) == 500


def test_security_xff_spoof_idempotency_isolation_and_blocked_edit_confirm(tmp_path: Path) -> None:
    # 1. X-Forwarded-For spoofing must NOT bypass rate limit when trust_proxy=False
    client = TestClient(create_app(settings=_cfg(tmp_path / "xff", rate_limit_per_min=2, trust_proxy=False)))
    assert client.post("/api/coach/ask", json={"user_text": "офсайд?"}, headers={"X-Forwarded-For": "1.1.1.1"}).status_code == 200
    assert client.post("/api/coach/ask", json={"user_text": "офсайд?"}, headers={"X-Forwarded-For": "2.2.2.2"}).status_code == 200
    assert client.post("/api/coach/ask", json={"user_text": "офсайд?"}, headers={"X-Forwarded-For": "3.3.3.3"}).status_code == 429

    # 2. Same Idempotency-Key across different queries must NOT return stale/foreign response
    c2 = TestClient(create_app(settings=_cfg(tmp_path / "idem2", rate_limit_per_min=20)))
    r1 = c2.post("/api/coach/ask", json={"user_text": "Поясни офсайд"}, headers={"Idempotency-Key": "shared-k"})
    r2 = c2.post("/api/coach/ask", json={"user_text": "Маю 20 хв на удари"}, headers={"Idempotency-Key": "shared-k"})
    assert r1.json()["request_id"] != r2.json()["request_id"]
    assert r2.json()["output"]["mode"] == "training"

    # 3. Blocked guardrail record cannot be edited or confirmed into ok
    r_blk = c2.post("/api/coach/ask", json={"user_text": "Сильно болить коліно після підкату"})
    blk_id = r_blk.json()["request_id"]
    assert c2.post(f"/api/coach/{blk_id}/confirm").status_code == 422
    assert c2.patch(f"/api/coach/{blk_id}", json={"output": {"mode": "chat", "answer": "Ок"}}).status_code == 422


def test_history_and_mutations_isolated_by_owner_and_multi_hop_proxy(tmp_path: Path) -> None:
    app = create_app(
        settings=_cfg(
            tmp_path / "own",
            rate_limit_per_min=20,
            trust_proxy=True,
            trust_proxy_hops=2,
        )
    )
    client = TestClient(app)

    h_a = {"X-Forwarded-For": "9.9.9.9, 10.1.1.1, 172.16.0.1"}
    h_b = {"X-Forwarded-For": "9.9.9.9, 10.2.2.2, 172.16.0.1"}

    r_a = client.post("/api/coach/ask", json={"user_text": "Поясни правило офсайду"}, headers=h_a)
    r_b = client.post("/api/coach/ask", json={"user_text": "Маю 15 хв на дриблінг"}, headers=h_b)
    assert r_a.status_code == 200 and r_b.status_code == 200
    id_a = r_a.json()["request_id"]
    id_b = r_b.json()["request_id"]

    from app.models import CoachRequest

    app.state.service.handle_ask(CoachRequest(user_text="офсайд?"), client_id="tg:777")

    hist_a = client.get("/api/history", headers=h_a).json()
    hist_b = client.get("/api/history", headers=h_b).json()
    assert [x["request_id"] for x in hist_a] == [id_a]
    assert [x["request_id"] for x in hist_b] == [id_b]

    assert client.post(f"/api/coach/{id_a}/confirm", headers=h_b).status_code == 403
    assert client.patch(
        f"/api/coach/{id_a}",
        json={"output": {"mode": "chat", "answer": "Чужа правка"}},
        headers=h_b,
    ).status_code == 403
    assert client.post(f"/api/coach/{id_a}/confirm", headers=h_a).status_code == 200

    # Legacy record with empty client_id must NOT be editable/confirmable by another client
    from app.models import RequestRecord
    from datetime import datetime, timezone

    app.state.service.storage.save_record(
        RequestRecord(
            request_id="legacy-empty-owner",
            client_id="",
            user_text="офсайд?",
            status="ok",
            provider="mock",
            provider_kind="mock",
            model="mock",
            latency_ms=1,
            result_json='{"mode":"chat","answer":"test"}',
            created_at=datetime.now(timezone.utc).isoformat(),
        )
    )
    assert client.post("/api/coach/legacy-empty-owner/confirm", headers=h_a).status_code == 403

    # CF-Connecting-IP takes precedence over multi-hop X-Forwarded-For when trust_proxy=True
    h_cf = {"CF-Connecting-IP": "198.51.100.77", "X-Forwarded-For": "9.9.9.9, 10.1.1.1, 172.16.0.1"}
    r_cf = client.post("/api/coach/ask", json={"user_text": "Поясни офсайд"}, headers=h_cf)
    assert r_cf.status_code == 200
    assert [x["request_id"] for x in client.get("/api/history", headers=h_cf).json()] == [r_cf.json()["request_id"]]

    # Browser session cookie isolates two users behind the exact same IP/NAT
    c_web1 = TestClient(app)
    c_web2 = TestClient(app)
    assert c_web1.get("/").status_code == 200
    assert c_web2.get("/").status_code == 200
    assert "coach_sid" in c_web1.cookies and "coach_sid" in c_web2.cookies
    assert c_web1.cookies["coach_sid"] != c_web2.cookies["coach_sid"]
    rw1 = c_web1.post("/api/coach/ask", json={"user_text": "Поясни офсайд"})
    rw2 = c_web2.post("/api/coach/ask", json={"user_text": "Маю 15 хв на дриблінг"})
    assert [x["request_id"] for x in c_web1.get("/api/history").json()] == [rw1.json()["request_id"]]
    assert [x["request_id"] for x in c_web2.get("/api/history").json()] == [rw2.json()["request_id"]]
    assert c_web2.post(f"/api/coach/{rw1.json()['request_id']}/confirm").status_code == 403
