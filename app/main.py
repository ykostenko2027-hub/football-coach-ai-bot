import time
import uuid
from fastapi import FastAPI, Request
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

UI_HTML = """<!DOCTYPE html>
<html lang="uk">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Футбольний тренер — Чат</title>
<style>
  * { box-sizing: border-box; margin: 0; padding: 0; }
  body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; background: #0f172a; color: #f8fafc; height: 100vh; display: flex; flex-direction: column; }
  header { background: #1e293b; padding: 12px 20px; display: flex; align-items: center; justify-content: space-between; border-bottom: 1px solid #334155; }
  header h1 { font-size: 16px; font-weight: 600; }
  .badge { padding: 4px 10px; border-radius: 999px; font-size: 12px; background: #065f46; color: #a7f3d0; }
  .badge.err { background: #991b1b; color: #fecaca; }
  #chat { flex: 1; overflow-y: auto; padding: 18px; display: flex; flex-direction: column; gap: 12px; }
  .msg { max-width: 82%; padding: 12px 16px; border-radius: 12px; font-size: 14px; line-height: 1.5; word-wrap: break-word; }
  .msg.user { align-self: flex-end; background: #2563eb; color: #fff; border-bottom-right-radius: 2px; }
  .msg.bot { align-self: flex-start; background: #1e293b; color: #f1f5f9; border-bottom-left-radius: 2px; border: 1px solid #334155; }
  .msg.bot .title { font-weight: 700; color: #38bdf8; margin-bottom: 6px; }
  .msg.bot .sec { margin-top: 8px; font-size: 13px; }
  .msg.bot .tag { display: inline-block; background: #334155; padding: 2px 8px; border-radius: 4px; font-size: 11px; margin-right: 6px; margin-bottom: 6px; }
  .msg.bot.blocked { border-color: #ef4444; background: #450a0a; color: #fca5a5; }
  .actions { margin-top: 10px; display: flex; gap: 8px; flex-wrap: wrap; }
  .actions button, .chip { padding: 5px 10px; font-size: 12px; border-radius: 6px; border: 1px solid #475569; background: #0f172a; color: #e2e8f0; cursor: pointer; }
  .meta { font-size: 11px; color: #94a3b8; margin-top: 6px; }
  footer { background: #1e293b; padding: 12px 20px; border-top: 1px solid #334155; }
  .input-row { display: flex; gap: 10px; align-items: center; }
  label { font-size: 12px; color: #94a3b8; display: block; margin-bottom: 4px; }
  input[type="text"] { flex: 1; padding: 10px 14px; border-radius: 8px; border: 1px solid #334155; background: #0f172a; color: #f8fafc; font-size: 14px; outline: none; }
  button.primary { padding: 10px 20px; border-radius: 8px; border: 0; background: #2563eb; color: #fff; font-weight: 600; cursor: pointer; }
  button:disabled { opacity: 0.5; cursor: not-allowed; }
  #field-err { color: #f87171; font-size: 12px; margin-top: 4px; min-height: 16px; }
</style>
</head>
<body>
  <header>
    <h1>⚽ Кишеньковий футбольний тренер</h1>
    <span id="health" class="badge" role="status" aria-live="polite">підключення...</span>
  </header>
  <div id="chat" aria-live="polite">
    <div class="msg bot">
      <div class="title">Привіт! Я твій футбольний тренер і експерт ⚽</div>
      <div>Введи умови тренування, запитай правило IFAB або попроси мотивацію на гру.</div>
      <div id="examples" class="actions"></div>
    </div>
  </div>
  <footer>
    <label for="inp" id="inp-label">Твій запит до тренера (2–1000 символів):</label>
    <div class="input-row">
      <input type="text" id="inp" aria-describedby="field-err" placeholder="Наприклад: Маю м'яч, стіну і 15 хвилин..." autocomplete="off">
      <button id="send" class="primary">Надіслати</button>
    </div>
    <div id="field-err" role="alert"></div>
  </footer>
<script>
let uiCfg = { min_length: 2, max_length: 1000 };

function esc(s) {
  const d = document.createElement('div');
  d.textContent = s == null ? '' : String(s);
  return d.innerHTML;
}

async function initUI() {
  try {
    const [hr, cr] = await Promise.all([fetch('/api/health'), fetch('/api/ui-config')]);
    const h = await hr.json();
    const el = document.getElementById('health');
    el.textContent = `${h.status.toUpperCase()} | ${h.provider} (${h.mode}) | KB: ${h.extra.kb_docs || 0}`;
    if (h.status !== 'ok') el.className = 'badge err';
    if (cr.ok) {
      uiCfg = await cr.json();
      const inp = document.getElementById('inp');
      inp.minLength = uiCfg.min_length;
      inp.maxLength = uiCfg.max_length;
      document.getElementById('inp-label').textContent = `Твій запит до тренера (${uiCfg.min_length}–${uiCfg.max_length} символів):`;
      const exBox = document.getElementById('examples');
      exBox.innerHTML = '';
      (uiCfg.examples || []).forEach(ex => {
        const b = document.createElement('button');
        b.className = 'chip';
        b.textContent = ex;
        b.onclick = () => { inp.value = ex; sendMsg(ex, false); };
        exBox.appendChild(b);
      });
    }
  } catch (e) {
    const el = document.getElementById('health');
    el.className = 'badge err';
    el.textContent = 'offline';
  }
}

function renderCard(d, userText, container) {
  let tags = `<span class="tag">джерело: ${esc(d.provider_kind)}</span>`;
  if (d.detected_intent) tags += `<span class="tag">🎯 намір: ${esc(d.detected_intent)}</span>`;
  if (d.cached) tags += `<span class="tag">⚡ з кешу</span>`;
  if (d.edited) tags += `<span class="tag">✏️ відредаговано</span>`;
  if (d.confirmed) tags += `<span class="tag">✅ збережено</span>`;
  const warnChecks = new Set(['kb_ungrounded', 'rag_lexical_degraded']);
  (d.checks || []).forEach(c => {
    const icon = warnChecks.has(c) ? '⚠️' : '✔';
    tags += `<span class="tag">${icon} ${esc(c)}</span>`;
  });

  let body = '';
  if (d.blocked_by_guardrail) {
    body = `<div class="title">🛑 Застереження безпеки</div><div>${esc(d.system_message)}</div>`;
  } else if (d.output && d.output.missing_info) {
    body = `<div class="title">❓ Даних не вистачає</div><div>${esc(d.output.missing_info)}</div>`;
  } else if (d.output && d.output.mode === 'training' && d.output.workout_plan) {
    const p = d.output.workout_plan;
    body = `<div class="title">📋 ${esc(p.title)} (${esc(p.total_minutes)} хв)</div>`;
    body += `<div class="sec"><strong>Розминка (${esc(p.warmup.duration_minutes)} хв):</strong> ${esc(p.warmup.description)}</div>`;
    p.drills.forEach(dr => {
      body += `<div class="sec"><strong>Вправа ${esc(dr.order)} (${esc(dr.duration_minutes)} хв):</strong> ${esc(dr.name)} — <em>${esc(dr.technique_tip)}</em></div>`;
    });
    body += `<div class="sec"><strong>Заминка (${esc(p.cooldown.duration_minutes)} хв):</strong> ${esc(p.cooldown.description)}</div>`;
    body += `<div class="sec">⚠️ ${esc(p.safety_note)}</div>`;
  } else if (d.output && d.output.mode === 'rule_explanation' && d.output.rule_explanation) {
    const r = d.output.rule_explanation;
    body = `<div class="title">📖 ${esc(r.topic)}</div><div><strong>IFAB:</strong> ${esc(r.official_ifab_rule)}</div><div class="sec"><strong>Аналогія:</strong> ${esc(r.simple_analogy)}</div>`;
  } else if (d.output && d.output.mode === 'motivation' && d.output.motivation) {
    const m = d.output.motivation;
    body = `<div class="title">🔥 ${esc(m.coach_persona)}</div><div>${esc(m.speech)}</div><div class="sec"><strong>«${esc(m.focus_slogan)}»</strong></div>`;
  } else if (d.output && d.output.mode === 'chat') {
    body = `<div>${esc(d.output.answer)}</div>`;
  }

  let srcHtml = '';
  if (d.sources && d.sources.length) {
    const items = d.sources.map(s => `• ${esc(s.title)} (${esc(s.score)})`).join('<br>');
    srcHtml = `<div class="sec" style="border-top:1px solid #334155;padding-top:6px;color:#cbd5e1;font-size:12px"><strong>📚 Знайдено в базі знань:</strong><br>${items}</div>`;
  }

  container.innerHTML = `<div>${tags}</div>${body}${srcHtml}<div class="actions" id="act-${esc(d.request_id)}"></div><div class="meta">id: ${esc(d.request_id)} | ${esc(d.latency_ms)} мс</div>`;
  const act = container.querySelector('.actions');
  const retryBtn = document.createElement('button');
  retryBtn.textContent = '🔄 Новий варіант';
  retryBtn.onclick = () => sendMsg(userText, true);
  act.appendChild(retryBtn);

  if (!d.confirmed && !d.blocked_by_guardrail) {
    const confBtn = document.createElement('button');
    confBtn.textContent = '✅ Підтвердити';
    confBtn.onclick = async () => {
      const r = await fetch(`/api/coach/${d.request_id}/confirm`, { method: 'POST' });
      if (r.ok) renderCard(await r.json(), userText, container);
    };
    act.appendChild(confBtn);
  }
}

async function sendMsg(customText, bypassCache) {
  const inp = document.getElementById('inp');
  const errEl = document.getElementById('field-err');
  const btn = document.getElementById('send');
  const chat = document.getElementById('chat');
  const text = (customText !== undefined ? customText : inp.value).trim();
  errEl.textContent = '';

  if (text.length < uiCfg.min_length || text.length > uiCfg.max_length) {
    errEl.textContent = `Введіть від ${uiCfg.min_length} до ${uiCfg.max_length} символів.`;
    return;
  }

  const uDiv = document.createElement('div');
  uDiv.className = 'msg user';
  uDiv.textContent = text;
  chat.appendChild(uDiv);

  const bDiv = document.createElement('div');
  bDiv.className = 'msg bot';
  bDiv.setAttribute('aria-busy', 'true');
  bDiv.textContent = 'Виконання: перевірка входу ▸ генерація ▸ валідація...';
  chat.appendChild(bDiv);
  chat.scrollTop = chat.scrollHeight;
  btn.disabled = true;

  try {
    const res = await fetch('/api/coach/ask', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'Idempotency-Key': crypto.randomUUID ? crypto.randomUUID() : String(Date.now())
      },
      body: JSON.stringify({ user_text: text, bypass_cache: Boolean(bypassCache) })
    });
    const d = await res.json();
    bDiv.removeAttribute('aria-busy');
    if (!res.ok) {
      bDiv.className = 'msg bot blocked';
      if (res.status === 422 && d.error && d.error.fields) {
        errEl.textContent = d.error.fields.map(f => f.message).join('; ');
      }
      const errKind = d.error ? d.error.kind : 'error';
      const errMsg = d.error ? d.error.message : 'Сталася помилка';
      const reqId = d.error ? d.error.request_id : '-';
      bDiv.innerHTML = `<div class="title">Помилка (${esc(errKind)})</div><div>${esc(errMsg)}</div><div class="actions"></div><div class="meta">request_id: ${esc(reqId)}</div>`;
      if (d.error && d.error.retryable) {
        const rb = document.createElement('button');
        rb.textContent = 'Повторити запит';
        rb.onclick = () => sendMsg(text, true);
        bDiv.querySelector('.actions').appendChild(rb);
      }
    } else {
      inp.value = '';
      if (d.blocked_by_guardrail) bDiv.className = 'msg bot blocked';
      renderCard(d, text, bDiv);
    }
  } catch (e) {
    bDiv.removeAttribute('aria-busy');
    bDiv.className = 'msg bot blocked';
    bDiv.textContent = 'Немає звʼязку із сервером. Перевірте мережу і спробуйте ще раз.';
  } finally {
    btn.disabled = false;
    chat.scrollTop = chat.scrollHeight;
  }
}

document.getElementById('send').onclick = () => sendMsg(undefined, false);
document.getElementById('inp').onkeydown = (e) => { if (e.key === 'Enter') sendMsg(undefined, false); };
initUI();
</script>
</body>
</html>
"""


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
    started_at = time.monotonic()

    application = FastAPI(title="Pocket Football Coach API", version=cfg.app_version)
    application.state.service = service
    application.state.news_service = news_service
    application.state.gateway = gateway
    application.state.telemetry = telemetry
    application.state.news_rate_limiter = news_rate_limiter
    application.state.kb_rate_limiter = kb_rate_limiter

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
    async def index() -> HTMLResponse:
        return HTMLResponse(content=UI_HTML)

    @application.get("/api/ui-config", response_model=UIConfigResponse)
    async def ui_config() -> UIConfigResponse:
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
    async def get_news(request: Request, user_id: str = "default", limit: int = 6) -> dict:
        client_id = request.client.host if request.client else "default"
        news_rate_limiter.check(client_id)
        return news_service.get_news(
            user_id=user_id,
            limit=max(1, min(limit, 20)),
            request_id=request.state.request_id,
        )

    @application.get("/api/news/prefs/{user_id}")
    async def get_news_prefs(user_id: str) -> dict:
        return news_service.get_prefs(user_id).to_dict()

    @application.post("/api/news/prefs/{user_id}/toggle")
    async def toggle_news_pref(request: Request, user_id: str, category: str, value: str) -> dict:
        client_id = request.client.host if request.client else "default"
        news_rate_limiter.check(client_id)
        return news_service.toggle_filter(user_id, category, value).to_dict()

    @application.get("/api/knowledge/search")
    async def search_knowledge(request: Request, q: str, top_k: int = 3) -> dict:
        client_id = request.client.host if request.client else "default"
        kb_rate_limiter.check(client_id)
        if len(q.strip()) < 2:
            raise AppError("validation_error", "Query 'q' must contain at least 2 characters", False, 422)
        return service.search_knowledge(
            q.strip(),
            top_k=max(1, min(top_k, 10)),
            request_id=request.state.request_id,
        )

    @application.get("/api/health", response_model=HealthResponse)
    async def health() -> HealthResponse:
        uptime_s = int(time.monotonic() - started_at)
        return service.get_health(uptime_s=uptime_s)

    @application.post("/api/coach/ask", response_model=CoachResponse)
    async def ask_coach(request: Request, body: CoachRequest) -> CoachResponse:
        rid = request.state.request_id
        client_id = request.client.host if request.client else "default"
        idem_key = request.headers.get("Idempotency-Key")
        telemetry.log(rid, "controller", "ask_received")
        response = service.handle_ask(
            body,
            request_id=rid,
            client_id=client_id,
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
    async def edit_coach_response(
        request_id: str, body: CoachEditRequest
    ) -> CoachResponse:
        return service.edit_response(request_id, body)

    @application.post("/api/coach/{request_id}/confirm", response_model=CoachResponse)
    async def confirm_coach_response(request_id: str) -> CoachResponse:
        return service.confirm_response(request_id)

    @application.get("/api/history", response_model=list[RequestRecord])
    async def history(limit: int = 20) -> list[RequestRecord]:
        return service.get_history(limit=limit)

    return application


app = create_app()
