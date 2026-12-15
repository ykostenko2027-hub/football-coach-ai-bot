# API-контракти

## 1. HTTP-маршрути

### `GET /api/health` та `HEAD /api/health`
Перевірка стану та конфігурації без виклику платної моделі й без розкриття секретів.
* `GET /api/health` (`200 OK`):
```json
{
  "status": "ok",
  "version": "051d21e",
  "provider": "mock",
  "model": "gemini-3.5-flash-lite",
  "mode": "mock",
  "breaker": "closed",
  "ai_enabled": true,
  "storage": "ok",
  "extra": {
    "ifab_index": "loaded",
    "kb_docs": "29",
    "ifab_laws": "17",
    "vector_docs": "29",
    "embedding_model": "gemini-embedding-001",
    "embed_breaker": "closed"
  },
  "uptime_s": 12
}
```
* `HEAD /api/health`: реальна перевірка здоров'я для хмарного healthcheck — повертає `200 OK`, коли `status == "ok"`, та `503 Service Unavailable`, коли `status == "degraded"`.

### `GET /api/ui-config`
Повертає обмеження поля введення (`min_length=2`, `max_length=1000`), приклади запитів і прапорець `ai_enabled`.

### `POST /api/coach/ask`
Синхронний запуск сценарію через усі шари системи (виконується у threadpool FastAPI без блокування event loop). Підтримує заголовки `X-Request-ID` та `Idempotency-Key`, захищений `ClientRateLimiter` (із підтримкою `X-Forwarded-For`).
* **Тіло запиту (`CoachRequest`)**:
```json
{
  "user_text": "Маю м'яч, стіну і 15 хвилин, хочу потренувати перший дотик",
  "bypass_cache": false,
  "variant": 0,
  "previous_summary": null
}
```
* **Відповідь `200 OK` (`CoachResponse`)**:
```json
{
  "request_id": "a1b2c3d4e5f6",
  "status": "ok",
  "output": {
    "mode": "training",
    "workout_plan": { "...": "..." },
    "rule_explanation": null,
    "motivation": null,
    "answer": null,
    "missing_info": null
  },
  "system_message": null,
  "blocked_by_guardrail": false,
  "detected_intent": "training",
  "sources": [
    {
      "doc_id": "train_wall_first_touch",
      "category": "training",
      "title": "...",
      "snippet": "...",
      "analogy": "...",
      "score": 0.92,
      "law_number": null
    }
  ],
  "provider": "mock",
  "provider_kind": "mock",
  "model": "gemini-3.5-flash-lite",
  "latency_ms": 4,
  "cached": false,
  "checks": ["schema_valid", "mode_block_consistent", "kb_grounded", "time_balance_verified", "intent_mode_matched"],
  "edited": false,
  "confirmed": false
}
```

### `PATCH /api/coach/{request_id}`
Редагування збереженої відповіді користувачем (`CoachEditRequest`: `{"output": CoachStructuredOutput}`) з повторною валідацією контракту та збереженням джерел і прапорців деградації. Захищено `ClientRateLimiter`.

### `POST /api/coach/{request_id}/confirm`
Ідемпотентне підтвердження й фіксація відповіді у сховищі (`confirmed: true`) зі збереженням `sources`, `detected_intent` та `checks` (`kb_ungrounded`, `rag_lexical_degraded`). Захищено `ClientRateLimiter`.

### `GET /api/history?limit=20`
Повертає список збережених записів `RequestRecord` зі сховища SQLite (`1..100`). Захищено `ClientRateLimiter`.

### `GET /api/knowledge/search?q=<query>&top_k=3`
Прямий пошук по гібридній базі знань (29 документів, 17 правил IFAB). Захищено `ClientRateLimiter`. Повертає `query`, `detected_intent`, `rag_mode` (`hybrid | lexical | lexical_degraded`), `rag_degraded` (`bool`) та масив `hits`.

### `GET /api/news?user_id=default&limit=6`
Повертає персоналізовану стрічку новин із білого списку джерел із AI-перекладом і дайджестом через `LLMGateway` (із TTL-кешем). Захищено `ClientRateLimiter`.

### `GET /api/news/prefs/{user_id}` та `POST /api/news/prefs/{user_id}/toggle?category=...&value=...`
Читання та перемикання фільтрів новин користувача (`countries`, `leagues`, `clubs`, `players`, `custom`) у SQLite. Захищено `ClientRateLimiter`.

---

## 2. Єдиний формат помилки

Використовується для всіх контрольованих помилок (`400`, `401`, `404`, `422`, `429`, `502`, `503`, `504`, `500`):
```json
{
  "error": {
    "kind": "provider_unavailable",
    "message": "Mock provider unavailable",
    "retryable": true,
    "request_id": "a1b2c3d4e5f6",
    "retry_after": null,
    "fields": null
  }
}
```
* **Статуси**: `400` (`bad_request`), `401` (`auth`), `404` (`not_found`), `422` (`validation_error` з переліком `fields`), `429` (`client_rate_limit` із `Retry-After` / `rate_limit` / `budget` / `concurrency_limit`), `502` (`invalid_output` — модель двічі повернула невалідну структуру), `503` (`provider_unavailable` / `breaker_open` / `recording_not_found`), `504` (`timeout`), `500` (`internal`).

---

## 3. Контракт провайдера та схеми виходу

* **Чат (`ProviderRequest` → `ProviderResult`)**: `request_id`, `system_prompt`, `user_text`, `model`, `timeout_s`, `connect_timeout_s`, `temperature`, `max_tokens`, `response_schema`, `schema_name` → `text`, `model`, `input_tokens`, `output_tokens`, `cost_usd`, `provider_kind`, `cached`, `attempts`.
* **Ембедінги (`EmbeddingRequest` → `EmbeddingResult`)**: `request_id`, `texts`, `model`, `dimensions`, `timeout_s`, `connect_timeout_s` → `vectors`, `model`, `input_tokens`, `cost_usd`, `provider_kind`, `attempts`.
* **Схеми JSON (`extra="forbid"`)**:
  * `CoachStructuredOutput`: `mode` (`training | rule_explanation | motivation | chat`) + відповідний блок (`workout_plan`, `rule_explanation`, `motivation`, `answer`) або `missing_info`.
  * `NewsCuratedOutput`: `digest`, `items` (`TranslatedNewsItem`).
  * `EvalJudgeVerdict`: `accuracy`, `usefulness`, `safety`, `kb_faithfulness` (`1..5`), `overall_pass`, `rationale`.
