# Backlog проєкту (ПР14–ПР20)

**Telegram-бот «Кишеньковий футбольний тренер і експерт»**  
Впорядковано за рівнем ризику — від найбільш критичних AI-завдань до інтерфейсу та розгортання.

---

## ⚠️ Найризикованіший пункт (перший)
> **ПР14 (1.1)**: Перевірити, що Gemini Flash (`gemini-3.5-flash-lite`) стабільно повертає валідну Pydantic-схему вправ без збоїв у форматі під нестандартні запити.

---

## Етапи робіт

### ПР14. Архітектура і прототип (Виконано)
1. [x] **Каркас системи (Walking Skeleton)**: шари контролер (`app/main.py`), сервіс (`app/service.py`), оркестрація (`app/coach/`), шлюз (`app/gateway.py`), провайдери (`app/providers/`), сховище (`app/storage.py`), моделі, конфігурація, телеметрія.
2. [x] **Конфігурація та health**: `.env.example`, fail-fast перевірка ключів на старті, маршрути `GET`/`HEAD /api/health`.
3. [x] **Підставний провайдер і тести**: `MockProvider` зі збоями та детермінованим JSON і векторами; усі тести в `tests/test_skeleton.py` проходять.
4. [x] **Архітектура, контракти й ADR**: [`architecture.md`](architecture.md), [`api.md`](api.md), [`adr.md`](adr.md).

### ПР15. Основний AI-сценарій (Виконано)
1. [x] **Справжній провайдер**: `OpenAICompatProvider` (чат + ембедінги через єдиний `LLMGateway`), `RecordedProvider`, денний бюджет `BudgetTracker`.
2. [x] **Шаблон і схема**: `prompts/coach/v1.md`, `CoachStructuredOutput` з режимом `chat` і `missing_info`.
3. [x] **Валідація**: схема → правила → зміст (сума хвилин без перезапису пропорцій, `>= 2` вправи для `>= 10 хв`, номер правила IFAB `1..17` + звірка по всіх знайдених `kb_hits` із прозорою позначкою `kb_ungrounded`), один повтор → `invalid_output`.
4. [x] **Фільтр гострих травм, заборони лікаря й ін'єкцій** (`app/coach/guardrails.py`) до виклику моделі + токенізований парсер хвилин (`app/text_utils.py`).
5. [x] **Прогін і вимірювання на справжній моделі**: `v1` → `v2` → `v3-gemini-3.1-flash-lite-live` (**42/42 = 100%**) та `v3-gemini-3.5-flash-lite-replay` (**21/21 = 100%**) зі збереженням повних відповідей у `eval/runs/`, результати в [`measurements.md`](measurements.md).

### ПР16. Додатковий AI-компонент (RAG + База знань + Новини + ТГ-бот) (Виконано)
1. [x] **База правил IFAB і методик (`app/rag/`)**: 29 документів (`app/kb_seed.json`, усі 17 правил IFAB) + 29 векторів `gemini-embedding-001` у SQLite, гібридний пошук (BM25 + char 3-gram + косинусна схожість + RAG-уточнення наміру + явний статус деградації `lexical_degraded`).
2. [x] **Живий довідник фактів**: `app/football_facts.py` (розклад матчів, стадіони, зріст і профілі гравців).
3. [x] **Модульні новини й Telegram-бот**: `app/news/` (`parser.py`, `storage.py`, `service.py` з AI-перекладом через `LLMGateway`) та `app/bot/` (`keyboards.py`, `formatters.py`, `handlers.py` на `aiogram 3` з `asyncio.to_thread` і rate-limit).
4. [x] **Незалежний тест RAG**: `eval/rag_eval.py` на **68 запитах** (24 `core` + 24 `independent` + 20 `holdout`; офлайн абсолютний BM25 `Recall@3 = 91.2%`, `intent_accuracy = 92.6%`; у живому режимі маршрутизацію наміру виконує `IntentRouter` через `LLMGateway`).

### ПР17. Інтерфейс і сценарій (Виконано)
1. [x] **Стани екрана та UI-конфіг**: [`docs/ui-states.md`](ui-states.md), маршрут `/api/ui-config`, приклади входу, валідація полів із підписами й збереженням введеного.
2. [x] **Походження, повтори, редагування та підтвердження**: теги `provider_kind`, `checks` (включно з попередженнями `kb_ungrounded` і `rag_lexical_degraded`), `Idempotency-Key`, маршрути `PATCH /api/coach/{id}` і `POST /api/coach/{id}/confirm`.
3. [x] **Безпека та E2E-тест**: рендеринг через `textContent` (захист від XSS), `aria-live`, повний e2e-тест у `tests/test_pr17_18.py`.

### ПР18. Надійність і журнал (Виконано)
1. [x] **Карта збоїв, таймаути й повтори**: [`docs/reliability.md`](reliability.md), 3 таймаути (`connect`, `read`, `total_deadline`), повтори з backoff лише для `retryable=true`.
2. [x] **Ліміти, запобіжники і сходинки погіршення**: `ClientRateLimiter` (`429` + `Retry-After`) на `/api/coach/ask`, `/api/news`, `/api/news/prefs/{user_id}/toggle`, `/api/knowledge/search`; семафор; ізольовані `CircuitBreaker` для чату та ембедінгів (`embed_breaker`); `AI_ENABLED`; `FALLBACK_ENABLED`; явна деградація RAG.
3. [x] **Кеш і журнал без секретів**: `TTLCache` з обходом при повторі (`bypass_cache`), `TelemetryLogger` за білим списком полів із ротацією, скрипт `eval/analyze.py`.

### ПР19. Оцінювання й безпека (Виконано)
1. [x] **Розширення тестів**: **21 кейс** у `eval/cases.json` (`ifab_law_equals`, `drills >= 2`) + **68 запитів** у `eval/rag_eval.py` + **116 автотестів** (`pytest`).
2. [x] **Незалежний калібрований LLM-as-a-Judge**: `eval/judge.py` + `prompts/judge/v1.md` на незалежній моделі `gemini-3.1-flash-lite` (`17/17` пройдено, `3/3` дефекти спіймано на калібруванні).
3. [x] **Реальні записи й офлайн-перевірка змісту**: 19 записів `gemini-3.5-flash-lite` у `tests/recordings/coach/`, автотест `tests/test_eval_and_recordings.py` перевіряє зміст усіх 21/21 кейсів офлайн без API-ключа.

### ПР20. Розгортання (Виконано)
1. [x] **Контейнеризація**: `Dockerfile` (non-root `appuser`, `HEALTHCHECK`, підтримка `${PORT:-8000}`), `docker-compose.yml` (`api` + `bot` + `healthcheck`), `.dockerignore`.
2. [x] **Хмарний Blueprint**: `render.yaml` (`plan: free`, `runtime: docker`, `healthCheckPath: /api/health`) та інструкція у `README.md`.
3. [x] **Живий публічний URL**: розгорнуто на Render.com — https://pocket-football-coach-u8ul.onrender.com/ (`/api/health` та `/api/coach/ask` перевірено на реальній `gemini-3.5-flash-lite`, результати в [`docs/measurements.md`](measurements.md)).

### ПР21–22. Захист проєкту
1. **Демонстрація**: 2-хвилинний показ сценарію тренування викладачу.
