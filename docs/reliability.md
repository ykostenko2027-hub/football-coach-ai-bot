# Надійність, кешування та спостережуваність (ПР18)

## 1. Карта зовнішніх залежностей і збоїв

| Залежність | Спосіб відмови | Як код дізнається | Що робить система | Що бачить людина | Вид помилки / Статус | Як відтворити |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Провайдер LLM** | Таймаут мережі / довга генерація | `APITimeoutError` / дедлайн | До `MAX_RETRIES=3` спроб з backoff; далі `fallback` або відмова | Повідомлення про перевантаження + кнопка повтору (або резервний план) | `timeout` (`504`, `retryable=true`) | `MOCK_FAILURE_RATE=1.0` `MOCK_FAILURE_KIND=timeout` |
| **Провайдер LLM** | Ліміт частоти (429) | `RateLimitError` | Повтор з урахуванням `Retry-After` і дедлайну; рахує запобіжник | «Спробуйте за хвилину» + кнопка повтору | `rate_limit` (`429`, `retryable=true`) | `MOCK_FAILURE_KIND=rate_limit` |
| **Провайдер LLM** | Падіння 5xx / обрив потоку | `APIConnectionError` / `InternalServerError` | Повтор до `MAX_RETRIES=3`; після `BREAKER_THRESHOLD=5` невдалих запитів розмикає `breaker` | Контрольована помилка або резервний план (`provider_kind=fallback`) | `provider_unavailable` / `breaker_open` (`503`, `retryable=true`) | `MOCK_FAILURE_KIND=unavailable` |
| **Провайдер LLM** | Невірний ключ / відхилений запит | `AuthenticationError` / `BadRequestError` | **Не** повторює, **не** розмикає запобіжник | Повідомлення про помилку налаштування без кнопки повтору | `auth` (`401`), `bad_request` (`400`), `retryable=false` | `MOCK_FAILURE_KIND=auth` |
| **Провайдер LLM** | Вчасна, але невалідна структура / хронометраж / `<2` вправи | `ValidationError` / `validate_output` | 1 повтор в оркестрації з точним текстом помилки; запобіжник не рахує | «Спробуйте переформулювати запит» | `invalid_output` (`502`, `retryable=false`) | `MOCK_FAILURE_KIND=invalid_json` |
| **Ембедінги (RAG)** | Таймаут, 429, вичерпано бюджет або збій мережі | `AppError` через `LLMGateway.embed(...)` -> `EmbeddingOutcome.error_kind` | Ізольований `embed_breaker` (не ламає основний чат!); переходить у лексичний BM25-пошук, **явно** логує `WARNING` (`embeddings_degraded`, `rag_status="lexical_degraded"`) та додає `rag_lexical_degraded` | Бейдж/примітка про лексичний режим у Web UI, Telegram, `rag_degraded=true` у `/api/knowledge/search` та `extra.embed_breaker` у `/api/health` | `rag_lexical_degraded` (деградація, `200`) | Вичерпати бюджет або змоделювати збій `provider.embed` |
| **Власні ліміти** | Флуд клієнта / вичерпано бюджет | `ClientRateLimiter` (на всіх HTTP-маршрутах + у Telegram на чат і новини) / атомарний `BudgetTracker` | Відхиляє до виклику моделі з `Retry-After: 15` (із урахуванням `X-Forwarded-For`) | Повідомлення про ліміт запитів або денний бюджет | `client_rate_limit` (`429`), `budget` (`429`, `retryable=false`) | `RATE_LIMIT_PER_MIN=2` або `BUDGET_DAILY_USD=0.0001` |
| **Сховище SQLite** | Помилка доступу до файлу БД | `sqlite3.Error` / `storage.ping()` | `GET /api/health` повертає `storage: error`, `status: degraded`; `HEAD /api/health` повертає **`503`** | Індикатор `DEGRADED` у шапці | `internal` (`500`, `retryable=false`) | Невалідний шлях `DB_PATH` |

---

## 2. Таймаути, повтори, ліміти, конкурентність і запобіжники

* **Неблокуюча обробка**: усі маршрути FastAPI (`app/main.py`) оголошені як синхронні `def` (виконуються у threadpool Starlette/AnyIO без блокування event loop), а в Telegram-боті (`app/bot/handlers.py`) усі виклики сервісів винесено в `asyncio.to_thread(...)`. Це гарантує миттєву відповідь `/api/health` під час генерації LLM і реальну роботу семафора `MAX_CONCURRENCY=5`.
* **Потокобезпека та межі пам'яті**: `BudgetTracker` (атомарний запис через `os.replace` під `Lock`), `CircuitBreaker`, `ClientRateLimiter` (з очищенням неактивних клієнтів), `TTLCache` (`OrderedDict`, ліміт 512 записів) і кеш ідемпотентності `CoachService._idempotency` (`OrderedDict`, ліміт 500 записів) захищені `threading.Lock` і не мають витоків пам'яті.
* **Таймаути**: `CONNECT_TIMEOUT_S=3.0` с, `LLM_TIMEOUT_S=15.0` с на спробу (`httpx.Timeout`, `max_retries=0`), спільний дедлайн запиту `TOTAL_DEADLINE_S=25.0` с.
* **Межа спроб**: єдиний метод `LLMGateway._execute(...)` робить до `MAX_RETRIES=3` спроб для генерації та до `2` спроб для ембедінгів лише при `retryable=True`; оркестрація робить максимум 1 повтор при `invalid_output`.
* **Ізольовані запобіжники**: `breaker` (для генерації чату/новин) і `embed_breaker` (для `gemini-embedding-001`) працюють незалежно — збій ембедінгів не зупиняє генерацію відповідей тренера. Обидва стани видно у `/api/health` (`breaker` та `extra.embed_breaker`), а `HEAD /api/health` повертає `503` при `status == "degraded"`.

---

## 3. Сходинки погіршення та кешування

* **Сходинки погіршення**:
  1. Основна модель + гібридний RAG (`provider_kind="main"` або `"mock"`).
  2. Відповідь із `TTLCache` (`provider_kind="cache"`, `cached=true`) — перевіряється **до** виклику RAG/ембедінгів, тому повторний запит не витрачає жодного мережевого виклику `gemini-embedding-001`.
  3. Явна деградація RAG до BM25 при збої ембедінгів (`rag_lexical_degraded` у `checks`, зберігається навіть після `PATCH`/`confirm`, `rag_degraded=true` у `/api/knowledge/search`, подія `WARNING` `embeddings_degraded`).
  4. Детермінований резервний шаблон тренування без моделі при `FALLBACK_ENABLED=1` (`provider_kind="fallback"`) або при вимкненому `AI_ENABLED=0` (`provider_kind="degraded"`).
  * *Політика щодо непідтверджених правил*: якщо правило IFAB у відповіді моделі не збігається зі знайденими документами KB, відповідь позначається прозорим маркером `kb_ungrounded` та попередженням у UI (зберігається в SQLite після `confirm`/`edit`).

---

## 4. Журнал і аналіз

* **Безпека журналу**: `TelemetryLogger` працює за білим списком полів (`ALLOWED_FIELDS`), маскує шаблони ключів (`sk-...`, `AIza...`, `Bearer ...`), використовує `RotatingFileHandler` і ніколи не записує `user_text` чи PII.
* **Аналіз (`python -m eval.analyze`)**: підраховує `p50_ms` / `p95_ms` за етапами (`controller`, `gateway`, `embeddings`, `service`), розподіл помилок за `error_kind`, кількість врятованих повтором запитів (`provider_call_success` і `embed_call_success` із `attempt > 1`), `cache_hits` та сумарні витрати `total_cost_usd`.
