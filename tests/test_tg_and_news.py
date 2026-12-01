from pathlib import Path
from fastapi.testclient import TestClient
from app.main import create_app
from app.models import CoachResponse, CoachStructuredOutput
from app.news import NewsService, parse_rss_xml
from app.settings import Settings
from app.tg_bot import (
    BTN_CHAT,
    BTN_FILTERS,
    BTN_NEWS,
    filter_categories_keyboard,
    filter_items_keyboard,
    format_coach_reply,
    format_news_message,
    main_reply_keyboard,
)


def _cfg(tmp_path: Path, **kw) -> Settings:
    data = {
        "llm_provider": "mock",
        "live_facts_enabled": False,
        "news_live_enabled": False,
        "db_path": str(tmp_path / "tg.db"),
        "log_file": str(tmp_path / "tg.log"),
        "recordings_dir": str(tmp_path / "rec"),
        "app_version": "test",
    }
    data.update(kw)
    return Settings(**data)


def test_loyal_chat_facts_stadium_height_and_match(tmp_path: Path) -> None:
    client = TestClient(create_app(settings=_cfg(tmp_path)))

    r_short = client.post("/api/coach/ask", json={"user_text": "офсайд?"})
    assert r_short.status_code == 200
    assert r_short.json()["output"]["mode"] == "rule_explanation"

    r_height = client.post("/api/coach/ask", json={"user_text": "Який зріст у Мбаппе?"})
    assert r_height.status_code == 200
    ans_h = r_height.json()["output"]["answer"]
    assert "178" in ans_h

    r_stad = client.post(
        "/api/coach/ask",
        json={"user_text": "Какой актуальный стадион сборной Англии?"},
    )
    assert r_stad.status_code == 200
    ans_s = r_stad.json()["output"]["answer"]
    assert "Вемблі" in ans_s or "Wembley" in ans_s

    r_match = client.post(
        "/api/coach/ask",
        json={"user_text": "Когда следующий матч Реал Мадрид?"},
    )
    assert r_match.status_code == 200
    body_m = r_match.json()
    assert "Реал Мадрид" in body_m["output"]["answer"]
    assert all(not s["doc_id"].startswith("ifab_") for s in body_m["sources"])
    assert body_m["sources"][0]["doc_id"] == "live_football_facts"


def test_retry_variant_gives_different_workouts_and_motivation(tmp_path: Path) -> None:
    client = TestClient(create_app(settings=_cfg(tmp_path)))
    q_train = "Маю м'яч, стіну і 15 хвилин, хочу потренувати перший дотик"
    w0 = client.post("/api/coach/ask", json={"user_text": q_train, "bypass_cache": True, "variant": 0}).json()
    w1 = client.post("/api/coach/ask", json={"user_text": q_train, "bypass_cache": True, "variant": 1}).json()
    w2 = client.post("/api/coach/ask", json={"user_text": q_train, "bypass_cache": True, "variant": 2}).json()
    titles = {
        w0["output"]["workout_plan"]["title"],
        w1["output"]["workout_plan"]["title"],
        w2["output"]["workout_plan"]["title"],
    }
    assert len(titles) == 3

    q_mot = "Налаштуй мене на матч у стилі Юргена Клоппа"
    m0 = client.post("/api/coach/ask", json={"user_text": q_mot, "bypass_cache": True, "variant": 0}).json()
    m1 = client.post("/api/coach/ask", json={"user_text": q_mot, "bypass_cache": True, "variant": 1}).json()
    assert m0["output"]["motivation"]["speech"] != m1["output"]["motivation"]["speech"]


def test_trusted_news_sources_db_and_pagination(tmp_path: Path) -> None:
    ns = NewsService(db_path=str(tmp_path / "src.db"), live_enabled=False)
    sources = ns.list_sources(only_enabled=True)
    names = {s["name"] for s in sources}
    assert len(sources) == 7
    assert "Fabrizio Romano (Instagram)" in names
    assert "Tribuna.com Україна" in names
    assert "Sport.ua" in names
    assert "BBC Sport Football" in names and "ESPN FC" in names
    assert "Football.ua" not in names and "UA-Football" not in names

    p1 = ns.get_news("u2", limit=2, offset=0)
    p2 = ns.get_news("u2", limit=2, offset=2)
    assert p1["items"][0]["title"] != p2["items"][0]["title"]
    assert p1["ai_digest"]


def test_rss_parser_and_news_filters_persistence(tmp_path: Path) -> None:
    sample_xml = """<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0"><channel>
      <item>
        <title>Реал Мадрид переміг у Ла Лізі</title>
        <link>https://example.com/1</link>
        <description>&lt;p&gt;Мбаппе оформив дубль&lt;/p&gt;</description>
        <pubDate>Tue, 01 Dec 2026 10:00:00 GMT</pubDate>
      </item>
    </channel></rss>"""
    parsed = parse_rss_xml(sample_xml, "TestFeed")
    assert len(parsed) == 1
    assert parsed[0]["title"] == "Реал Мадрид переміг у Ла Лізі"
    assert parsed[0]["summary"] == "Мбаппе оформив дубль"

    ns = NewsService(db_path=str(tmp_path / "news.db"), live_enabled=False)
    prefs = ns.toggle_filter("u1", "clubs", "Реал Мадрид")
    assert "Реал Мадрид" in prefs.clubs
    prefs = ns.add_custom_tag("u1", "Довбик")
    assert "Довбик" in prefs.custom

    news = ns.get_news("u1", limit=5)
    assert news["matched_count"] >= 1
    assert any("Реал Мадрид" in item.get("matched_tags", []) for item in news["items"])

    ns.reset_prefs("u1")
    assert ns.get_prefs("u1").all_selected_labels() == []


def test_news_http_endpoints(tmp_path: Path) -> None:
    client = TestClient(create_app(settings=_cfg(tmp_path)))
    t = client.post(
        "/api/news/prefs/42/toggle",
        params={"category": "players", "value": "Голанд"},
    )
    assert t.status_code == 200
    assert "Голанд" in t.json()["players"]

    r = client.get("/api/news", params={"user_id": "42"})
    assert r.status_code == 200
    assert len(r.json()["items"]) >= 1


def test_telegram_keyboards_and_html_escaping(tmp_path: Path) -> None:
    rk = main_reply_keyboard()
    labels = [btn.text for row in rk.keyboard for btn in row]
    assert BTN_CHAT in labels and BTN_NEWS in labels and BTN_FILTERS in labels

    ns = NewsService(db_path=str(tmp_path / "ui.db"), live_enabled=False)
    prefs = ns.toggle_filter("99", "clubs", "Барселона")
    cat_kb = filter_categories_keyboard(prefs)
    assert len(cat_kb.inline_keyboard) == 4
    items_kb = filter_items_keyboard("clubs", prefs)
    flat_texts = [b.text for row in items_kb.inline_keyboard for b in row]
    assert any("✅ Барселона" in t for t in flat_texts)

    news_html = format_news_message(ns.get_news("99"))
    assert "Барселона" in news_html

    resp = CoachResponse(
        request_id="r1",
        status="ok",
        output=CoachStructuredOutput(mode="chat", answer="<script>alert(1)</script> Вемблі"),
        provider="mock",
        model="gemini-1.5-flash",
        latency_ms=5,
    )
    rendered = format_coach_reply(resp)
    assert "&lt;script&gt;" in rendered and "<script>" not in rendered
