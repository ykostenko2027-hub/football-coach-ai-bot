# Надійність, кешування та спостережуваність (ПР18)

## 1. Карта зовнішніх залежностей і збоїв

| Залежність | Спосіб відмови | Як код дізнається | Що робить система | Що бачить людина | Вид помилки / Статус | Як відтворити |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Провайдер LLM** | Таймаут мережі / довга генерація | `APITimeoutError` / дедлайн | До `MAX_RETRIES=3` спроб з backoff; далі `fallback` або відмова | Повідомлення про перевантаження + кнопка повтору (або резервний план) | `timeout` (`504`, `retryable=true`) | `MOCK_FAILURE_RATE=1.0` `MOCK_FAILURE_KIND=timeout` |
| **Провайдер LLM** | Ліміт частоти (429) | `RateLimitError` | Повтор з урахуванням `Retry-After` і дедлайну; рахує запобіжник | «Спробуйте за хвилину» + кнопка повтору | `rate_limit` (`429`, `retryable=true`) | `MOCK_FAILURE_KIND=rate_limit` |
| **Провайдер LLM** | Падіння 5xx / обрив потоку | `APIConnectionError` / `InternalServerError` | Повтор до `MAX_RETRIES=3`; після `BREAKER_THRESHOLD=5` невдалих запитів розмикає запобіжник | Контрольована помилка або резервний план (`provider_kind=fallback`) | `provider_unavailable` / `breaker_open` (`503`, `retryable=true`) | `MOCK_FAILURE_KIND=unavailable` |
| **Провайдер LLM** | Невірний ключ / відхилений запит | `AuthenticationError` / `BadRequestError` | **Не** повторює, **не** розмикає запобіжник | Повідомлення про помилку налаштування без кнопки повтору | `auth` (`401`), `bad_request` (`400`), `retryable=false` | `MOCK_FAILURE_KIND=auth` |
| **Провайдер LLM** | Вчасна, але невалідна структура | `ValidationError` / `validate_output` | 1 повтор в оркестрації з текстом помилки; запобіжник не рахує | «Спробуйте переформулювати запит» | `invalid_output` (`502`, `retryable=false`) | `MOCK_FAILURE_KIND=invalid_json` |
| **Ембедінги (RAG)** | Таймаут, 429, вичерпано бюджет або збій мережі | `AppError` через `LLMGateway.embed(...)` -> `EmbeddingOutcome.error_kind` | Переходить у лексичний BM25-пошук, **явно** логує `WARNING` (`embeddings_degraded`, `rag_status="lexical_degraded"`) та додає перевірку `rag_lexical_degraded` | Бейдж/примітка про лексичний режим у Web UI, Telegram та `rag_degraded=true` у `/api/knowledge/search` | `rag_lexical_degraded` (деградація, `200`) | Вичерпати бюджет або передати невалідний `embed` у шлюзі |
| **Власні ліміти** | Флуд клієнта / вичерпано бюджет | `ClientRateLimiter` (на `/api/coach/ask`, `/api/news`, `/api/news/prefs/{user_id}/toggle`, `/api/knowledge/search`) / `BudgetTracker` | Відхиляє до виклику моделі з `Retry-After: 15` (для клієнта) | Повідомлення про ліміт запитів або денний бюджет | `client_rate_limit` (`429`), `budget` (`429`, `retryable=false`) | `RATE_LIMIT_PER_MIN=2` або `BUDGET_DAILY_USD=0.0001` |
| **Сховище SQLite** | Помилка доступу до файлу БД | `sqlite3.Error` / `storage.ping()` | `/api/health` повертає `storage: error`, `status: degraded` | Індикатор `DEGRADED` у шапці | `internal` (`500`, `retryable=false`) | Невалідний шлях `DB_PATH` |

---

## 2. Таймаути, повтори, ліміти та запобіжник

* **Таймаути**: `CONNECT_TIMEOUT_S=3.0` с, `LLM_TIMEOUT_S=8.0` с на спробу (встановлено в `httpx.Timeout` клієнта OpenAI з `max_retries=0`), спільний дедлайн запиту `TOTAL_DEADLINE_S=15.0` с. Кожна спроба отримує залишок `min(timeout_s, deadline - now)`.
* **Межа спроб**: Шлюз робить до `MAX_RETRIES=3` спроб для генерації та до `2` спроб для ембедінгів лише при `retryable=True`; оркестрація робить максимум 1 повтор при `invalid_output`. У найгіршому разі на одне натискання — не більше $3 \times 2 = 6$ звертань до генерації.
* **Ліміти**: `RATE_LIMIT_PER_MIN=20` на клієнта захищає `/api/coach/ask`, `/api/news`, `/api/news/prefs/{user_id}/toggle` та `/api/knowledge/search`; семафор `MAX_CONCURRENCY=5` і `BUDGET_DAILY_USD=1.0` контролюють **усі** виклики моделі — чат, AI-переклад новин і ембедінги запитів через єдиний `LLMGateway`.
* **Запобіжник (`CircuitBreaker`)**: Рахує лише повністю невдалі запити доступності (`timeout`, `rate_limit`, `unavailable`, `mid_stream_error`), не накручуючись на проміжних повторах. Поріг — `BREAKER_THRESHOLD=5`, час відновлення — `BREAKER_COOLDOWN_S=15` с. Стан (`closed | open | half_open`) видно в `/api/health` і в журналі (`WARNING`).

---

## 3. Сходинки погіршення та кешування

* **Сходинки погіршення**:
  1. Основна модель + гібридний RAG (`provider_kind="main"` або `"mock"`).
  2. Відповідь із TTL-кешу (`provider_kind="cache"`, `cached=true`).
  3. Явна деградація RAG до BM25 при збої ембедінгів (`rag_lexical_degraded` у `checks`, `rag_degraded=true` у `/api/knowledge/search`, подія `WARNING` `embeddings_degraded`).
  4. Детермінований резервний шаблон тренування без моделі при `FALLBACK_ENABLED=1` (`provider_kind="fallback"`) або при вимкненому `AI_ENABLED=0` (`provider_kind="degraded"`).
  * *Політика щодо непідтверджених правил*: якщо правило IFAB у відповіді моделі не збігається зі знайденими документами KB, відповідь позначається прозорим маркером `kb_ungrounded` та попередженням у UI (замість примусової підміни номера правила).
* **Кеш (`TTLCache`)**: Ключ — `sha256` від `(model, prompt_version, schema, user_text, temperature, owner_id)`, `CACHE_TTL_S=300` с. Помилки не кешуються. Кнопка «🔄 Новий варіант» передає `bypass_cache=true`.

---

## 4. Журнал і результати перевірки збоями

* **Безпека журналу**: `TelemetryLogger` працює за білим списком полів (`ALLOWED_FIELDS`), маскує шаблони ключів (`sk-...`, `AIza...`), використовує `RotatingFileHandler` і ніколи не записує `user_text` чи PII.
* **Аналіз (`python -m eval.analyze`)**: Підраховує `p50_ms` / `p95_ms` за етапами (`controller`, `gateway`, `embeddings`, `service`), розподіл помилок за `error_kind`, кількість врятованих повтором запитів, `cache_hits` та сумарні витрати `total_cost_usd`. На повторному потоці запитів кеш скорочує кількість звертань до провайдера та витрати на повторних запитах на **50%**.
