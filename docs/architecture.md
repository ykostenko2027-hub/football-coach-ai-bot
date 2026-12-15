# Архітектура системи

## 1. Рівень контексту та контейнерів

```mermaid
flowchart LR
    User["Гравець-аматор (Людина)"] -->|"HTTPS / HTML UI"| WebUI["Веб-інтерфейс (/)"]
    User -->|"Telegram"| TGBot["Telegram-бот (app/bot/)"]
    WebUI -->|"HTTP JSON"| Server["FastAPI API (app/main.py)"]
    TGBot -->|"прямий виклик сервісів"| Service["CoachService + NewsService"]
    Server --> Service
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
* **Код**: прийом HTTP/Telegram, rate limiting (`ClientRateLimiter`), гвардрейли (травми, prompt injection), валідація контрактів (Pydantic), гібридний RAG (BM25 + вектори в SQLite), єдиний шлюз `LLMGateway` (бюджет, повтори, семафор, `CircuitBreaker`, телеметрія), збереження історії в SQLite, JSON-журнал.
* **Модель**: усі виклики чату (`gemini-3.5-flash-lite`) та ембедінгів (`gemini-embedding-001`) проходять виключно через `LLMGateway` і `app/providers/` — прямого імпорту `openai` поза `app/providers/` у проєкті немає.

---

## 2. Шари та модульна структура (`app/`)

| Пакет / Модуль | Шар | Обов'язок |
| :--- | :--- | :--- |
| `app/main.py` | HTTP Контролер + Web UI | Маршрути FastAPI (`/`, `/api/coach/*`, `/api/news*`, `/api/knowledge/search`, `/api/health`), `ClientRateLimiter` на всіх ресурсоємних ендпоїнтах, єдиний формат помилок, `X-Request-ID`. |
| `app/bot/` | Telegram UI | Розділений на `keyboards.py` (клавіатури та пресети), `formatters.py` (HTML-форматування з екрануванням та бейджами деградації), `handlers.py` (роутер, bounded cache запитів, запуск polling). `app/tg_bot.py` — тонкий фасад зворотної сумісності. |
| `app/service.py` | Прикладний сервіс | `CoachService` (ідемпотентність, `ClientRateLimiter`, координація оркестрації та сховища, `/api/health`, `/api/knowledge/search` із логуванням деградації RAG). |
| `app/coach/` | Оркестрація AI | Розділений на `guardrails.py` (травми та prompt injection), `prompts.py` (версіонований шаблон `prompts/coach/v1.md`, стиль тренерів), `validators.py` (перевірка JSON, хвилин, IFAB `1..17`, grounding-чеки), `orchestrator.py` (`CoachOrchestrator`, кеш, RAG, live-факти, деградація). `app/orchestration.py` — тонкий фасад. |
| `app/rag/` | База знань та пошук | Розділений на `text.py` (нормалізація, стемінг, синоніми, стоп-слова), `intents.py` (визначення наміру), `store.py` (`FootballKnowledgeBase`, SQLite-індекс, BM25 + cosine RRF, явний статус `SearchMeta` / `lexical_degraded`). `app/knowledge.py` — тонкий фасад. |
| `app/news/` | Агрегація та переклад новин | Розділений на `storage.py` (SQLite таблиці джерел та фільтрів), `parser.py` (RSS/Atom XML-парсер, фільтрація за тегами), `service.py` (`NewsService` з AI-перекладом і дайджестом через `LLMGateway` і TTL-кешем). |
| `app/embeddings.py` | Клієнт ембедінгів | `GatewayEmbeddingClient` — тонка обгортка поверх `LLMGateway.embed(...)` із кешем запитів та `EmbeddingOutcome` (повертає причину помилки замість тихого ковтання). |
| `app/gateway.py` | Шлюз LLM і ембедінгів | Єдина точка входу для `generate()` та `embed()`: `BudgetTracker`, `CircuitBreaker`, `Semaphore`, повтори з backoff і дедлайном, телеметрія. |
| `app/providers/` | Абстракція провайдера | `BaseProvider`, `OpenAICompatProvider` (чат + ембедінги через єдиний `OpenAI` клієнт), `MockProvider` (детерміновані відповіді й вектори + ін'єкція збоїв), `RecordedProvider` (`record`/`replay`/`passthrough`). |
| `app/storage.py` | Сховище історії | `BaseStorage` і `SQLiteStorage` (запити, редагування, підтвердження). |
| `app/models.py`, `app/settings.py`, `app/telemetry.py`, `app/budget.py`, `app/cache.py`, `app/text_utils.py`, `app/football_facts.py` | Контракти й інфраструктура | Pydantic-схеми, fail-fast конфігурація `.env`, JSON-журнал із білим списком полів, облік денного бюджету, TTL-кеш, парсер хвилин, live-факти про футбол. |
