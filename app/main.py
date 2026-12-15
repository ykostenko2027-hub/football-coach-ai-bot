import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
import time
import uuid
from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse
from app.gateway import LLMGateway
from app.models import (
    AppError,
    CoachEditRequest,
    CoachRequest,
    CoachResponse,
    ErrorDetail,
    ErrorResponse,
    HealthResponse,
    RequestRecord,
    UIConfigResponse,
)
from app.coach import CoachOrchestrator
from app.news import NewsService
from app.service import ClientRateLimiter, CoachService
from app.settings import Settings, load_settings
from app.storage import BaseStorage, SQLiteStorage
from app.telemetry import TelemetryLogger

STATIC_UI_PATH = Path(__file__).resolve().parent / "static" / "index.html"
UI_HTML = STATIC_UI_PATH.read_text(encoding="utf-8")


SESSION_COOKIE_NAME = "coach_sid"


def _client_id(request: Request, trust_proxy: bool = False, proxy_hops: int = 1) -> str:
    if trust_proxy:
        cf_ip = request.headers.get("CF-Connecting-IP", "").strip()
        if cf_ip:
            return cf_ip
        forwarded = request.headers.get("X-Forwarded-For", "").strip()
        if forwarded:
            parts = [p.strip() for p in forwarded.split(",") if p.strip()]
            if parts:
                idx = max(0, len(parts) - max(1, proxy_hops))
                return parts[idx]
        real_ip = request.headers.get("X-Real-IP", "").strip()
        if real_ip:
            return real_ip
    return request.client.host if request.client else "default"


def _owner_id(request: Request, trust_proxy: bool = False, proxy_hops: int = 1) -> str:
    sid = request.cookies.get(SESSION_COOKIE_NAME, "").strip()
    if sid and len(sid) >= 16 and sid.isalnum():
        return f"web:{sid}"
    return _client_id(request, trust_proxy, proxy_hops)


def create_app(
    settings: Settings | None = None,
    storage: BaseStorage | None = None,
) -> FastAPI:
    cfg = settings or load_settings()
    telemetry = TelemetryLogger(cfg.log_file)
    db = storage or SQLiteStorage(cfg.db_path)
    gateway = LLMGateway(cfg, telemetry)
    orchestrator = CoachOrchestrator(cfg, gateway, telemetry)
    service = CoachService(cfg, orchestrator, db, telemetry)
    news_service = NewsService(
        db_path=cfg.db_path,
        live_enabled=cfg.news_live_enabled,
        settings=cfg,
        gateway=gateway,
        telemetry=telemetry,
    )
    news_rate_limiter = ClientRateLimiter(cfg.rate_limit_per_min)
    kb_rate_limiter = ClientRateLimiter(cfg.rate_limit_per_min)
    read_rate_limiter = ClientRateLimiter(max(cfg.rate_limit_per_min * 2, 30))
    started_at = time.monotonic()
    bot_state = {"status": "disabled"}

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        bot_task: asyncio.Task | None = None
        bot_obj = None
        dp_obj = None
        if cfg.run_bot_with_api and cfg.telegram_bot_token.strip():
            try:
                from app.bot import create_bot_from_services

                bot_obj, dp_obj = create_bot_from_services(
                    cfg.telegram_bot_token,
                    service,
                    news_service,
                    news_rate_limiter=news_rate_limiter,
                )

                async def _poll_bot() -> None:
                    try:
                        if hasattr(bot_obj, "delete_webhook"):
                            await bot_obj.delete_webhook(drop_pending_updates=False)
                        bot_state["status"] = "running"
                        print("[bot] Telegram polling started")
                        telemetry.log("bot-startup", "bot", "polling_started")
                        await dp_obj.start_polling(bot_obj, handle_signals=False)
                    except asyncio.CancelledError:
                        bot_state["status"] = "stopped"
                        raise
                    except Exception as exc:
                        bot_state["status"] = f"error:{type(exc).__name__}"
                        print(f"[bot] Polling failed: {type(exc).__name__}: {exc}")
                        telemetry.log(
                            "bot-polling",
                            "bot",
                            "polling_error",
                            level="ERROR",
                            status="error",
                            error_type=type(exc).__name__,
                        )

                bot_task = asyncio.create_task(_poll_bot())
            except Exception as exc:
                bot_state["status"] = f"error:{type(exc).__name__}"
                print(f"[bot] Init failed: {type(exc).__name__}: {exc}")
                telemetry.log(
                    "bot-startup",
                    "bot",
                    "bot_init_failed",
                    level="ERROR",
                    status="error",
                    error_type=type(exc).__name__,
                )
        elif cfg.run_bot_with_api:
            print("[bot] RUN_BOT_WITH_API=1, but TELEGRAM_BOT_TOKEN is empty; bot skipped")
        try:
            yield
        finally:
            if dp_obj is not None:
                try:
                    await dp_obj.stop_polling()
                except Exception:
                    pass
            if bot_task is not None:
                bot_task.cancel()
                try:
                    await bot_task
                except asyncio.CancelledError:
                    pass
                except Exception:
                    pass
            if bot_obj is not None:
                try:
                    await bot_obj.session.close()
                except Exception:
                    pass

    application = FastAPI(title="Pocket Football Coach API", version=cfg.app_version, lifespan=lifespan)
    application.state.service = service
    application.state.news_service = news_service
    application.state.gateway = gateway
    application.state.telemetry = telemetry
    application.state.news_rate_limiter = news_rate_limiter
    application.state.kb_rate_limiter = kb_rate_limiter
    application.state.read_rate_limiter = read_rate_limiter

    @application.middleware("http")
    async def attach_request_id(request: Request, call_next):
        rid = request.headers.get("X-Request-ID") or uuid.uuid4().hex[:12]
        request.state.request_id = rid
        response = await call_next(request)
        response.headers["X-Request-ID"] = rid
        return response

    @application.exception_handler(AppError)
    async def handle_app_error(request: Request, exc: AppError) -> JSONResponse:
        rid = getattr(request.state, "request_id", uuid.uuid4().hex[:12])
        payload = ErrorResponse(
            error=ErrorDetail(
                kind=exc.kind,
                message=exc.message,
                retryable=exc.retryable,
                request_id=rid,
                retry_after=exc.retry_after,
            )
        )
        headers = {"X-Request-ID": rid}
        if exc.retry_after:
            headers["Retry-After"] = str(exc.retry_after)
        return JSONResponse(
            status_code=exc.status_code,
            content=payload.model_dump(),
            headers=headers,
        )

    @application.exception_handler(RequestValidationError)
    async def handle_validation_error(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        rid = getattr(request.state, "request_id", uuid.uuid4().hex[:12])
        telemetry.log(rid, "controller", "validation_error", status="error", error_kind="validation_error")
        fields = [
            {
                "field": str(err.get("loc", ["body"])[-1]),
                "message": str(err.get("msg", "Invalid field")),
            }
            for err in exc.errors()
        ]
        payload = ErrorResponse(
            error=ErrorDetail(
                kind="validation_error",
                message="Перевірте правильність введених даних.",
                retryable=False,
                request_id=rid,
                fields=fields,
            )
        )
        return JSONResponse(
            status_code=422,
            content=payload.model_dump(),
            headers={"X-Request-ID": rid},
        )

    @application.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        rid = getattr(request.state, "request_id", uuid.uuid4().hex[:12])
        telemetry.log(
            rid,
            "controller",
            "unexpected_error",
            level="ERROR",
            status="error",
            error_kind="internal",
            error_type=type(exc).__name__,
        )
        payload = ErrorResponse(
            error=ErrorDetail(
                kind="internal",
                message="Внутрішня помилка сервера. Спробуйте пізніше.",
                retryable=False,
                request_id=rid,
            )
        )
        return JSONResponse(
            status_code=500,
            content=payload.model_dump(),
            headers={"X-Request-ID": rid},
        )

    @application.get("/", response_class=HTMLResponse)
    def index(request: Request) -> HTMLResponse:
        resp = HTMLResponse(content=UI_HTML)
        sid = request.cookies.get(SESSION_COOKIE_NAME, "").strip()
        if not (sid and len(sid) >= 16 and sid.isalnum()):
            is_https = (
                request.url.scheme == "https"
                or request.headers.get("X-Forwarded-Proto", "").lower() == "https"
            )
            resp.set_cookie(
                key=SESSION_COOKIE_NAME,
                value=uuid.uuid4().hex,
                httponly=True,
                samesite="lax",
                secure=is_https,
                max_age=60 * 60 * 24 * 30,
            )
        return resp

    @application.get("/api/ui-config", response_model=UIConfigResponse)
    def ui_config() -> UIConfigResponse:
        return UIConfigResponse(
            min_length=2,
            max_length=1000,
            examples=[
                "Маю м'яч, стіну і 15 хвилин, хочу потренувати перший дотик",
                "Коли наступний матч Реал Мадрид?",
                "Який актуальний стадіон збірної Англії?",
                "Який зріст у Кіліана Мбаппе?",
            ],
            ai_enabled=cfg.ai_enabled,
        )

    @application.get("/api/news")
    def get_news(request: Request, user_id: str = "default", limit: int = 6) -> dict:
        news_rate_limiter.check(_client_id(request, cfg.trust_proxy, cfg.trust_proxy_hops))
        return news_service.get_news(
            user_id=user_id,
            limit=max(1, min(limit, 20)),
            request_id=request.state.request_id,
        )

    @application.get("/api/news/prefs/{user_id}")
    def get_news_prefs(request: Request, user_id: str) -> dict:
        read_rate_limiter.check(_client_id(request, cfg.trust_proxy, cfg.trust_proxy_hops))
        return news_service.get_prefs(user_id).to_dict()

    @application.post("/api/news/prefs/{user_id}/toggle")
    def toggle_news_pref(request: Request, user_id: str, category: str, value: str) -> dict:
        news_rate_limiter.check(_client_id(request, cfg.trust_proxy, cfg.trust_proxy_hops))
        return news_service.toggle_filter(user_id, category, value).to_dict()

    @application.get("/api/knowledge/search")
    def search_knowledge(request: Request, q: str, top_k: int = 3) -> dict:
        kb_rate_limiter.check(_client_id(request, cfg.trust_proxy, cfg.trust_proxy_hops))
        if len(q.strip()) < 2:
            raise AppError("validation_error", "Query 'q' must contain at least 2 characters", False, 422)
        return service.search_knowledge(
            q.strip(),
            top_k=max(1, min(top_k, 10)),
            request_id=request.state.request_id,
        )

    @application.get("/api/health", response_model=HealthResponse)
    def health() -> HealthResponse:
        uptime_s = int(time.monotonic() - started_at)
        h = service.get_health(uptime_s=uptime_s)
        h.extra["telegram_bot"] = bot_state["status"]
        return h

    @application.head("/api/health", include_in_schema=False)
    def health_head() -> Response:
        uptime_s = int(time.monotonic() - started_at)
        h = service.get_health(uptime_s=uptime_s)
        return Response(status_code=200 if h.status == "ok" else 503)

    @application.post("/api/coach/ask", response_model=CoachResponse)
    def ask_coach(request: Request, body: CoachRequest) -> CoachResponse:
        rid = request.state.request_id
        client_id = _client_id(request, cfg.trust_proxy, cfg.trust_proxy_hops)
        owner_id = _owner_id(request, cfg.trust_proxy, cfg.trust_proxy_hops)
        idem_key = request.headers.get("Idempotency-Key")
        telemetry.log(rid, "controller", "ask_received")
        response = service.handle_ask(
            body,
            request_id=rid,
            client_id=client_id,
            owner_id=owner_id,
            idempotency_key=idem_key,
        )
        telemetry.log(
            rid,
            "controller",
            "ask_responded",
            status=response.status,
            provider_kind=response.provider_kind,
            cached=response.cached,
            duration_ms=response.latency_ms,
        )
        return response

    @application.patch("/api/coach/{request_id}", response_model=CoachResponse)
    def edit_coach_response(
        request: Request, request_id: str, body: CoachEditRequest
    ) -> CoachResponse:
        cid = _client_id(request, cfg.trust_proxy, cfg.trust_proxy_hops)
        oid = _owner_id(request, cfg.trust_proxy, cfg.trust_proxy_hops)
        read_rate_limiter.check(cid)
        return service.edit_response(request_id, body, client_id=oid)

    @application.post("/api/coach/{request_id}/confirm", response_model=CoachResponse)
    def confirm_coach_response(request: Request, request_id: str) -> CoachResponse:
        cid = _client_id(request, cfg.trust_proxy, cfg.trust_proxy_hops)
        oid = _owner_id(request, cfg.trust_proxy, cfg.trust_proxy_hops)
        read_rate_limiter.check(cid)
        return service.confirm_response(request_id, client_id=oid)

    @application.get("/api/history", response_model=list[RequestRecord])
    def history(request: Request, limit: int = 20) -> list[RequestRecord]:
        cid = _client_id(request, cfg.trust_proxy, cfg.trust_proxy_hops)
        oid = _owner_id(request, cfg.trust_proxy, cfg.trust_proxy_hops)
        read_rate_limiter.check(cid)
        return service.get_history(limit=max(1, min(limit, 100)), client_id=oid)

    return application


app = create_app()
