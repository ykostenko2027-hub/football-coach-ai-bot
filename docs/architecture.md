# Архітектура системи

## 1. Рівень контексту та контейнерів

```mermaid
flowchart LR
    User["Гравець-аматор (Людина)"] -->|"HTTPS / HTML UI"| WebUI["Веб-інтерфейс (app/static/index.html)"]
    User -->|"Telegram"| TGBot["Telegram-бот (app/bot/)"]
    WebUI -->|"HTTP JSON"| Server["FastAPI API (app/main.py)"]
    TGBot -->|"asyncio.to_thread"| Service["CoachService + NewsService"]
    Server -->|"threadpool (def routes)"| Service
    Service --> Coach["Оркестрація AI (app/coach/)"]
    Service --> News["Новини (app/news/)"]
    Coach --> RAG["Гібридний RAG (app/rag/)"]
    Service --> DB[("SQLite (історія, KB, новини)")]
    Coach --> Gateway["LLMGateway (app/gateway.py)"]
    RAG -->|"ембедінги запиту"| Gateway
    News -->|"переклад і дайджест"| Gateway
    Gateway --> Providers["Провайдери (app/providers/)"]
    Providers -->|"HTTPS OpenAI-compat"| LLM["Gemini API (chat + embeddings)"]
```

* **Людина**: вводить запит у довільній формі (веб-інтерфейс або Telegram), редагує/підтверджує план тренування і контролює безпеку виконання вправи на полі.
* **Код**: неблокуючий прийом HTTP (`def`-роути у threadpool FastAPI) і Telegram (`asyncio.to_thread`), rate limiting (`ClientRateLimiter` з підтримкою `X-Forwarded-For`), гвардрейли (гострі травми, заборона лікаря, prompt injection), перевірка `TTLCache` до мережевого RAG, сувора валідація контрактів (Pydantic, сума хвилин, `>= 2` вправи для `>= 10 хв`), гібридний RAG (BM25 + вектори в SQLite + RAG-уточнення наміру), єдиний шлюз `LLMGateway` (потокобезпечні `BudgetTracker`, ізольовані `CircuitBreaker` + `embed_breaker`, `Semaphore`, повтори з backoff і дедлайном, телеметрія), SQLite-сховище, JSON-журнал.
* **Модель**: усі виклики чату (`gemini-3.5-flash-lite`), ембедінгів (`gemini-embedding-001`), AI-редактора новин і незалежного LLM-судді (`gemini-3.1-flash-lite`) проходять виключно через `LLMGateway` і `app/providers/` — прямого імпорту `openai` поза `app/providers/` у проєкті немає.

---

## 2. Шари та модульна структура (`app/`)

| Пакет / Модуль | Шар | Обов'язок |
| :--- | :--- | :--- |
| `app/main.py` + `app/static/index.html` | HTTP Контролер + Web UI | Синхронні `def`-маршрути FastAPI (`/`, `/api/coach/*`, `/api/news*`, `/api/knowledge/search`, `GET`/`HEAD /api/health`), винесений статичний HTML/JS UI, `ClientRateLimiter` на всіх ендпоїнтах, єдиний формат помилок, `X-Request-ID`. |
| `app/bot/` | Telegram UI | `keyboards.py`, `formatters.py` (HTML-екранування + бейджі `kb_ungrounded` і `rag_lexical_degraded`), `handlers.py` (`asyncio.to_thread` для всіх блокуючих сервісів, `ClientRateLimiter` на новини, обмежені `OrderedDict`). `app/tg_bot.py` — тонкий фасад. |
| `app/service.py` | Прикладний сервіс | `CoachService` (обмежений потокобезпечний `OrderedDict` ідемпотентності на 500 записів, потокобезпечний `ClientRateLimiter` з очищенням застарілих клієнтів, збереження й відновлення `sources`/`detected_intent`/`rag_degraded` при `edit`/`confirm`, `/api/health` з `embed_breaker`). |
| `app/coach/` | Оркестрація AI | `guardrails.py` (заборона лікаря, гострі травми/суглоби/неврологія, винятки для профілактики, 3-ї особи, симуляції та легкої м'язової крепатури, prompt injection), `prompts.py`, `validators.py` (JSON, точний баланс хвилин, `>= 2` вправи для `>= 10 хв`, IFAB `1..17` + `kb_ungrounded`), `orchestrator.py` (перевірка `TTLCache` до RAG, синхронізація `intent` при впевненому IFAB-збігу). |
| `app/rag/` | База знань та пошук | `text.py` (нормалізація, стемінг, футбольні синоніми, стоп-слова), `intents.py` (`detect_intent_with_confidence`), `store.py` (`FootballKnowledgeBase`, SQLite-індекс, BM25 + char 3-gram + `gemini-embedding-001`, RAG-уточнення наміру без сліпого бусту дефолтного `chat`, явний `SearchMeta` / `lexical_degraded`). |
| `app/news/` | Агрегація та переклад новин | `storage.py` (SQLite джерела й фільтри), `parser.py` (RSS/Atom XML-парсер), `service.py` (`NewsService` з AI-перекладом і дайджестом через `LLMGateway` і TTL-кешем). |
| `app/embeddings.py` | Клієнт ембедінгів | `GatewayEmbeddingClient` поверх `LLMGateway.embed(...)` із кешем запитів та `EmbeddingOutcome`. |
| `app/gateway.py` | Шлюз LLM і ембедінгів | Єдиний метод `_execute(...)` для `call()` та `embed()` без дублювання коду: потокобезпечні `BudgetTracker`, ізольовані `CircuitBreaker` і `embed_breaker`, `Semaphore`, повтори з backoff/дедлайном і телеметрія. |
| `app/providers/` | Абстракція провайдера | `BaseProvider`, `OpenAICompatProvider` (чат + ембедінги через єдиний `OpenAI` клієнт), `MockProvider` + `mock_templates.py` (шаблони винесено окремо, реалістичний mock-суддя), `RecordedProvider` (`record`/`replay`/`passthrough`). |
| `app/storage.py` | Сховище історії | `BaseStorage` і `SQLiteStorage` (запити, редагування, підтвердження, `detected_intent`, `sources_json`, `rag_degraded`). |
| `app/models.py`, `app/settings.py`, `app/telemetry.py`, `app/budget.py`, `app/cache.py`, `app/text_utils.py`, `app/football_facts.py` | Контракти й інфраструктура | Pydantic-схеми, fail-fast `.env`, JSON-журнал із білим списком полів, потокобезпечний атомарний `BudgetTracker`, обмежений потокобезпечний `TTLCache`, токенізований парсер хвилин (години+хвилини, адитивні блоки, захист від не-хвилинних лічильників) і парсер номерів IFAB. |
