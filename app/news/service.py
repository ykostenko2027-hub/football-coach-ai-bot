import hashlib
import json
from pathlib import Path
import re
import time
import uuid
from app.cache import TTLCache
from app.gateway import LLMGateway
from app.models import AppError, NewsCuratedOutput, ProviderRequest
from app.news.parser import fetch_trusted_feeds, filter_items_by_prefs
from app.news.storage import FALLBACK_NEWS, NewsStorage, UserNewsPrefs
from app.settings import Settings
from app.telemetry import TelemetryLogger

NEWS_PROMPT_DIR = Path(__file__).resolve().parent.parent.parent / "prompts" / "news"
NEWS_PROMPT_VERSION = "v1"
MAX_TITLE_CHARS = 220
MAX_SUMMARY_CHARS = 280
NEWS_USER_INSTRUCTION = (
    "Переклади заголовки й описи новин із зовнішнього блоку українською мовою "
    "та поверни валідний JSON за схемою NewsCuratedOutput."
)


def load_news_prompt(version: str = NEWS_PROMPT_VERSION) -> tuple[dict[str, str], str]:
    content = (NEWS_PROMPT_DIR / f"{version}.md").read_text(encoding="utf-8")
    _, header, body = content.split("---", 2)
    meta = {}
    for line in header.strip().splitlines():
        k, v = line.split(":", 1)
        meta[k.strip()] = v.strip().strip('"')
    return meta, body.strip()


def sanitize_external_text(text: str, max_len: int) -> str:
    cleaned = text.replace("<<<", "").replace(">>>", "")
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned[:max_len]


def render_news_prompt(body: str, items: list[dict], selected_tags: list[str]) -> str:
    payload_in = [
        {
            "index": idx,
            "source": sanitize_external_text(str(it.get("source", "")), 60),
            "title": sanitize_external_text(str(it.get("title", "")), MAX_TITLE_CHARS),
            "summary": sanitize_external_text(str(it.get("summary", "")), MAX_SUMMARY_CHARS),
        }
        for idx, it in enumerate(items)
    ]
    focus_raw = ", ".join(selected_tags) if selected_tags else "головні світові та українські новини"
    focus = sanitize_external_text(focus_raw, 180)
    payload_json = json.dumps(payload_in, ensure_ascii=False)
    return body.replace("{{ focus }}", focus).replace("{{ news_payload }}", payload_json)


def _fallback_digest(items: list[dict], selected_tags: list[str]) -> str:
    unique_sources = list(dict.fromkeys(it["source"] for it in items[:6]))
    focus_txt = (
        f"за фільтром ({', '.join(selected_tags)})"
        if selected_tags
        else "з головних футбольних подій"
    )
    return (
        f"ШІ відібрав {len(items)} новин {focus_txt} "
        f"із перевірених джерел: {', '.join(unique_sources)}."
    )


class NewsService:
    def __init__(
        self,
        db_path: str = "data/coach.db",
        live_enabled: bool = True,
        settings: Settings | None = None,
        gateway: LLMGateway | None = None,
        telemetry: TelemetryLogger | None = None,
    ) -> None:
        self.db_path = db_path
        self.live_enabled = live_enabled
        self.settings = settings
        self.gateway = gateway
        self.telemetry = telemetry
        self.storage = NewsStorage(db_path=db_path)
        self.cache = TTLCache(ttl_s=300)
        cache_ttl = settings.cache_ttl_s if settings else 300
        self.translation_cache = TTLCache(ttl_s=cache_ttl)
        self.prompt_meta, self.prompt_body = load_news_prompt()

    def list_sources(self, only_enabled: bool = True) -> list[dict]:
        return self.storage.list_sources(only_enabled=only_enabled)

    def get_prefs(self, user_id: str) -> UserNewsPrefs:
        return self.storage.get_prefs(user_id)

    def save_prefs(self, prefs: UserNewsPrefs) -> UserNewsPrefs:
        return self.storage.save_prefs(prefs)

    def toggle_filter(self, user_id: str, category: str, value: str) -> UserNewsPrefs:
        return self.storage.toggle_filter(user_id, category, value)

    def add_custom_tag(self, user_id: str, tag: str) -> UserNewsPrefs:
        return self.storage.add_custom_tag(user_id, tag)

    def reset_prefs(self, user_id: str) -> UserNewsPrefs:
        return self.storage.reset_prefs(user_id)

    def _log(self, request_id: str, event: str, **fields) -> None:
        if self.telemetry is not None:
            self.telemetry.log(request_id, "news", event, stage="news", **fields)

    def _fetch_trusted_feeds(
        self,
        custom_tags: list[str] | None = None,
        refresh: bool = False,
    ) -> list[dict]:
        if not self.live_enabled:
            return []
        tag_key = ",".join(sorted(t.lower() for t in (custom_tags or [])))
        cache_key = f"trusted_news_pool:{tag_key}"
        if not refresh:
            cached = self.cache.get(cache_key)
            if cached is not None:
                return cached
        sources = self.list_sources(only_enabled=True)
        collected = fetch_trusted_feeds(sources, custom_tags=custom_tags)
        if collected:
            self.cache.set(cache_key, collected)
        return collected

    def _translation_cache_key(self, items: list[dict], selected_tags: list[str]) -> str:
        model = self.settings.llm_model if self.settings else "fallback"
        fingerprint = [
            {
                "source": it.get("source", ""),
                "title": it.get("title", ""),
                "summary": it.get("summary", ""),
            }
            for it in items
        ]
        payload = json.dumps(
            {
                "model": model,
                "prompt_version": NEWS_PROMPT_VERSION,
                "schema": self.prompt_meta["schema"],
                "tags": sorted(selected_tags),
                "items": fingerprint,
            },
            sort_keys=True,
            ensure_ascii=False,
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def _ai_translate_and_curate(
        self,
        items: list[dict],
        selected_tags: list[str],
        request_id: str | None = None,
    ) -> tuple[list[dict], str, bool]:
        if not items:
            return items, "", False

        rid = request_id or f"news-{uuid.uuid4().hex[:8]}"
        translated = [dict(it) for it in items]

        if self.gateway is None:
            return translated, _fallback_digest(translated, selected_tags), False

        if self.settings and not self.settings.ai_enabled:
            self._log(
                rid,
                "news_ai_disabled_degraded",
                level="WARNING",
                provider_kind="degraded",
                fallback=True,
            )
            return translated, _fallback_digest(translated, selected_tags), False

        cache_key = self._translation_cache_key(translated, selected_tags)
        cached_val = self.translation_cache.get(cache_key)
        if cached_val is not None:
            cached_items, cached_digest = cached_val
            self._log(
                rid,
                "news_translation_cache_hit",
                cached=True,
                provider_kind="cache",
                model=self.settings.llm_model if self.settings else "unknown",
            )
            return [dict(it) for it in cached_items], cached_digest, True

        system_prompt = render_news_prompt(self.prompt_body, translated, selected_tags)
        timeout_s = max(self.settings.llm_timeout_s, 12.0) if self.settings else 12.0
        connect_timeout_s = self.settings.connect_timeout_s if self.settings else 3.0
        total_deadline_s = max(self.settings.total_deadline_s, 15.0) if self.settings else 15.0
        model = self.settings.llm_model if self.settings else "mock"

        req = ProviderRequest(
            request_id=rid,
            system_prompt=system_prompt,
            user_text=NEWS_USER_INSTRUCTION,
            model=model,
            timeout_s=timeout_s,
            connect_timeout_s=connect_timeout_s,
            temperature=float(self.prompt_meta["temperature"]),
            max_tokens=int(self.prompt_meta["max_tokens"]),
            response_schema=NewsCuratedOutput.model_json_schema(),
            schema_name="news_curated_output",
        )
        self._log(
            rid,
            "news_curate_start",
            prompt_version=NEWS_PROMPT_VERSION,
            schema=self.prompt_meta["schema"],
            model=model,
        )
        started = time.perf_counter()
        try:
            result = self.gateway.call(req, deadline=time.monotonic() + total_deadline_s)
            parsed = NewsCuratedOutput.model_validate_json(result.text)
        except AppError as err:
            self._log(
                rid,
                "news_curate_fallback",
                level="WARNING",
                status="error",
                error_kind=err.kind,
                fallback=True,
                latency_ms=int((time.perf_counter() - started) * 1000),
            )
            return translated, _fallback_digest(translated, selected_tags), False
        except ValueError:
            self._log(
                rid,
                "news_curate_fallback",
                level="WARNING",
                status="error",
                error_kind="invalid_output",
                fallback=True,
                latency_ms=int((time.perf_counter() - started) * 1000),
            )
            return translated, _fallback_digest(translated, selected_tags), False

        by_idx = {item.index: item for item in parsed.items}
        for idx, it in enumerate(translated):
            tr = by_idx.get(idx)
            if tr is not None:
                if tr.title_uk.strip():
                    it["title"] = tr.title_uk.strip()
                if tr.summary_uk.strip():
                    it["summary"] = tr.summary_uk.strip()
        digest = parsed.digest.strip() or _fallback_digest(translated, selected_tags)

        self.translation_cache.set(cache_key, ([dict(it) for it in translated], digest))
        self._log(
            rid,
            "news_curate_complete",
            status="ok",
            provider_kind=result.provider_kind,
            model=result.model,
            cached=False,
            latency_ms=int((time.perf_counter() - started) * 1000),
        )
        return translated, digest, False

    def get_news(
        self,
        user_id: str,
        limit: int = 6,
        offset: int = 0,
        refresh: bool = False,
        request_id: str | None = None,
    ) -> dict:
        prefs = self.get_prefs(user_id)
        selected = prefs.all_selected_labels()
        raw_items = self._fetch_trusted_feeds(custom_tags=prefs.custom, refresh=refresh)
        used_fallback = False
        if not raw_items:
            raw_items = list(FALLBACK_NEWS)
            used_fallback = True

        if not selected:
            pool = raw_items
        else:
            pool = filter_items_by_prefs(raw_items, prefs)
            if not pool and not used_fallback:
                pool = filter_items_by_prefs(FALLBACK_NEWS, prefs)

        total = len(pool)
        start = offset % total if total else 0
        page = (pool[start:] + pool[:start])[:limit] if total else []
        page_uk, digest, translation_cached = self._ai_translate_and_curate(
            page,
            selected,
            request_id=request_id,
        )
        return {
            "items": page_uk,
            "matched_count": total,
            "filters": prefs.to_dict(),
            "fallback": used_fallback,
            "sources_count": len(self.list_sources(only_enabled=True)),
            "ai_digest": digest,
            "translation_cached": translation_cached,
        }
