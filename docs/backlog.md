# Backlog проєкту (ПР14–ПР20)

**Telegram-бот «Карманний футбольний тренер і експерт»**  
Впорядковано за рівнем ризику — від найбільш критичних AI-завдань до інтерфейсу та розгортання.

---

## ⚠️ Найризикованіший пункт (перший)
> **ПР14 (1.1)**: Перевірити, що Gemini Flash (`gemini-3.5-flash-lite`) стабільно повертає валідну Pydantic-схему вправ без збоїв у форматі під нестандартні запити.

---

## Етапи робіт

### ПР14. Архітектура і прототип (Виконано)
1. [x] **Каркас системи (Walking Skeleton)**: модулі `app/` (`main`, `service`, `orchestration`, `gateway`, `providers`, `storage`, `models`, `settings`, `telemetry`).
2. [x] **Конфігурація та health**: `.env.example`, перевірка ключів на старті, маршрут `/api/health`.
3. [x] **Підставний провайдер і тести**: `MockProvider` зі збоями та детермінованим JSON; усі 8 тестів у `tests/test_skeleton.py` проходять.
4. [x] **Архітектура, контракти й ADR**: [`architecture.md`](architecture.md), [`api.md`](api.md), [`adr.md`](adr.md).

### ПР15. Основний AI-сценарій (Виконано)
1. [x] **Справжній провайдер**: `OpenAICompatProvider` (Gemini / OpenAI / Ollama через конфігурацію), записаний провайдер, денний бюджет.
2. [x] **Шаблон і схема**: `prompts/coach/v1.md`, `CoachStructuredOutput` з режимом `chat` і `missing_info`.
3. [x] **Валідація**: схема → правила → зміст, хвилини рахує код, один повтор → `invalid_output`.
4. [x] **Фільтр травм і ін'єкцій** до виклику моделі.
5. [x] **Прогін**: `eval/run.py`, результати в `eval/runs/`, аналіз у [`measurements.md`](measurements.md).
6. [x] **Прогін і вимірювання на справжній моделі** — виконано (`eval/runs/v1-gemini-2.5-flash-baseline.json` та `v2-gemini-3.5-flash-lite-final.json`, заповнено `docs/measurements.md`).

### ПР16. Додатковий AI-компонент (RAG + База знань + Новини + ТГ-бот) (Виконано)
1. [x] **База правил IFAB і методик**: `app/kb_seed.json` + SQLite `kb_documents`, гібридний пошук (BM25 + char 3-gram + intent) у `app/knowledge.py`.
2. [x] **Живий довідник фактів**: `app/football_facts.py` (розклад матчів, стадіони збірних/клубів, зріст і профілі гравців).
3. [x] **Парсер новин і Telegram-бот**: `app/news.py` (RSS + фільтри по країнах, лігах, клубах, гравцях) та `app/tg_bot.py` (`aiogram 3`).
4. [x] **Ізольований тест RAG**: `eval/rag_eval.py` — `Recall@1 = 1.0`, `Recall@3 = 1.0`, `intent_accuracy = 1.0`.

### ПР17. Інтерфейс і сценарій (Виконано)
1. [x] **Стани екрана та UI-конфіг**: [`docs/ui-states.md`](ui-states.md), маршрут `/api/ui-config`, приклади входу, валідація полів із підписами й збереженням введеного.
2. [x] **Походження, повтори, редагування та підтвердження**: теги `provider_kind`, `checks`, `Idempotency-Key`, маршрути `PATCH /api/coach/{id}` і `POST /api/coach/{id}/confirm`.
3. [x] **Безпека та E2E-тест**: рендеринг через `textContent` (захист від XSS), `aria-live`, повний e2e-тест у `tests/test_pr17_18.py`.

### ПР18. Надійність і журнал (Виконано)
1. [x] **Карта збоїв, таймаути й повтори**: [`docs/reliability.md`](reliability.md), 3 таймаути (`connect`, `read`, `total_deadline`), повтори з backoff лише для `retryable=true`.
2. [x] **Ліміти, запобіжник і сходинки погіршення**: `ClientRateLimiter` (`429` + `Retry-After`), семафор, `CircuitBreaker` (стан у `/api/health`), `AI_ENABLED`, резервний `FALLBACK_ENABLED`.
3. [x] **Кеш і журнал без секретів**: `TTLCache` з обходом при повторі (`bypass_cache`), `TelemetryLogger` за білим списком полів із ротацією, скрипт `eval/analyze.py`.

### ПР19. Оцінювання й безпека (Виконано)
1. [x] **Розширення тестів**: 18 кейсів у `eval/cases.json` (нормальні, крайні, негативні, адверсарні) + 24 запити в `eval/rag_eval.py` (`Recall@1 = 1.0`, `Recall@3 = 1.0`).
2. [x] **Тести на Jailbreak**: regex-фільтр `INJECTION_PATTERNS`, $100\%$ блокування (`6/6` у `v2` eval) + ізоляція зовнішніх новин у `prompts/news/v1.md`.
3. [x] **Реальні вимірювання**: `v2-gemini-3.5-flash-lite-final` (`33/36 = 91.7%`), реальні записи у `tests/recordings/coach/`, заповнена таблиця в `docs/measurements.md`.

### ПР20. Розгортання (Виконано)
1. [x] **Контейнеризація**: `Dockerfile`, `docker-compose.yml` (`api` + `bot` + `healthcheck`), `.dockerignore`.
2. [x] **Документація запуску**: оновлено `README.md` та синхронізовано `docs/passport.md`.

### ПР21–22. Захист проєкту
1. **Демонстрація**: 2-хвилинний показ сценарію тренування викладачу.
