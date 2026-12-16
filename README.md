# Кишеньковий футбольний тренер та експерт (Pocket Football Coach)

AI-асистент для футболістів-аматорів: генерація персональних тренувань під наявний інвентар, розбір усіх 17 правил IFAB, налаштування на гру та кураторство футбольних новин.

---

## 📂 Структура проєкту

* [`app/`](app/) — модульна серверна частина (FastAPI + aiogram 3):
  * [`app/coach/`](app/coach/) — оркестрація AI (`orchestrator.py`, перевірка `TTLCache` до RAG), guardrails гострих травм, заборони лікаря й prompt injection (`guardrails.py`), версіоновані промпти (`prompts.py`), валідатори балансу часу, `>= 2` вправ і IFAB (`validators.py`).
  * [`app/rag/`](app/rag/) — гібридний RAG (29 документів, усі 17 правил IFAB, BM25 + `gemini-embedding-001` у SQLite, RAG-уточнення наміру, явна деградація `lexical_degraded`).
  * [`app/news/`](app/news/) — RSS/HTML-парсер (`parser.py`), SQLite-фільтри та джерела (`storage.py`), AI-переклад і дайджест через `LLMGateway` (`service.py`).
  * [`app/bot/`](app/bot/) — Telegram-інтерфейс (`keyboards.py`, `formatters.py`, `handlers.py` з `asyncio.to_thread` і rate-limit на новини).
  * [`app/gateway.py`](app/gateway.py), [`app/embeddings.py`](app/embeddings.py), [`app/providers/`](app/providers/) — єдиний шлюз без дублювання (`_execute`) для чату, новин, ембедінгів і судді (`mock` / `recorded` / `gemini`), із потокобезпечним атомарним бюджетом, повторами, семафором та ізольованими `breaker` / `embed_breaker`.
  * [`app/main.py`](app/main.py), [`app/static/index.html`](app/static/index.html), [`app/service.py`](app/service.py) — неблокуючі `def`-маршрути FastAPI, винесений статичний веб-чат `/`, `ClientRateLimiter` (з `X-Forwarded-For`), реальний `GET`/`HEAD /api/health` (`503` при деградації).
* [`tests/`](tests/) — автотести (`pytest`, **90+ тестів**) та **19 реальних записів** `tests/recordings/coach/` із офлайн-перевіркою змісту всіх 21 кейсів.
* [`eval/`](eval/) — 21 eval-кейс ([`cases.json`](eval/cases.json) із `ifab_law_equals` і `drills >= 2`), прогін зі збереженням повних відповідей ([`run.py`](eval/run.py)), незалежний калібрований LLM-as-a-Judge ([`judge.py`](eval/judge.py)), 68-кейсовий RAG-бенчмарк ([`rag_eval.py`](eval/rag_eval.py): 24 `core` + 24 `independent` + 20 `holdout`) та аналіз логів ([`analyze.py`](eval/analyze.py)).
* [`docs/`](docs/) — [`passport.md`](docs/passport.md), [`architecture.md`](docs/architecture.md), [`api.md`](docs/api.md), [`adr.md`](docs/adr.md), [`measurements.md`](docs/measurements.md), [`ui-states.md`](docs/ui-states.md), [`reliability.md`](docs/reliability.md), [`backlog.md`](docs/backlog.md).
* [`Dockerfile`](Dockerfile) (non-root `appuser` + `HEALTHCHECK`), [`docker-compose.yml`](docker-compose.yml), [`render.yaml`](render.yaml) — локальний контейнер і хмарний Blueprint-деплой на Render.com.

---

## 🚀 Запуск з чистого клону

1. Скопіюйте шаблон налаштувань (за замовчуванням увімкнено `LLM_PROVIDER=mock`, ключ не потрібен):
   ```powershell
   copy .env.example .env
   ```
2. Встановіть залежності:
   ```powershell
   pip install -r requirements.txt
   ```
3. Запустіть веб-сервер (API + веб-чат):
   ```powershell
   uvicorn app.main:app --reload
   ```
   Відкрийте у браузері: `http://127.0.0.1:8000` (перевірка стану: `http://127.0.0.1:8000/api/health`).
4. Або запустіть Telegram-бота (потрібен `TELEGRAM_BOT_TOKEN` у `.env` від `@BotFather`):
   ```powershell
   python run_bot.py
   ```

---

## 🐳 Запуск у Docker

1. Переконайтеся, що створено `.env` (`copy .env.example .env`).
2. Запустіть лише веб-чат та API (працює навіть без `TELEGRAM_BOT_TOKEN` у режимі `mock`):
   ```powershell
   docker compose up -d --build api
   ```
3. Або запустіть разом API + Telegram-бота (потрібен `TELEGRAM_BOT_TOKEN` у `.env`):
   ```powershell
   docker compose up -d --build
   ```
   Перевірка стану: `http://127.0.0.1:8000/api/health`. Зупинка: `docker compose down`.

---

## ☁️ Хмарний деплой (Render.com)

**Живий розгорнутий застосунок:**
- Веб-чат: https://pocket-football-coach-u8ul.onrender.com/
- Healthcheck: https://pocket-football-coach-u8ul.onrender.com/api/health (`GET` повертає JSON зі статусом `ok`, `HEAD` повертає `200` або `503` при деградації)

Репозиторій містить готовий Blueprint [`render.yaml`](render.yaml) для безкоштовного деплою (`plan: free`, `runtime: docker`, `healthCheckPath: /api/health`):

1. Запуште актуальний стан гілки `main` на GitHub.
2. У кабінеті [Render.com](https://dashboard.render.com/) натисніть **New → Blueprint** і виберіть цей GitHub-репозиторій.
3. Render автоматично підхопить `render.yaml` і попросить ввести секретні змінні **`LLM_API_KEY`** (ваш ключ Gemini API) та **`TELEGRAM_BOT_TOKEN`** (токен від `@BotFather`, щоб Telegram-бот працював разом із веб-сервісом завдяки `RUN_BOT_WITH_API=1`; якщо токен не потрібен, залиште порожнім — веб-чат та API все одно запустяться).
4. Натисніть **Apply** — після збірки образу Render видасть публічну HTTPS-адресу сервісу (для цього проєкту — https://pocket-football-coach-u8ul.onrender.com/).

> **Обмеження Free Tier на Render:**
> 1. **Сон контейнера (15 хв без HTTP-трафіку):** коли контейнер засинає, фонове опитування Telegram-бота (`run_polling`) зупиняється до наступного HTTP-запиту (холодний старт триває ~30–50 с). Не запускайте бота з тим самим `TELEGRAM_BOT_TOKEN` одночасно локально й на Render (конфлікт `getUpdates`).
> 2. **Ефемерна файлова система без Persistent Disk:** після перезапуску або передеплою файли `data/coach.db`, `data/budget.json` та `logs/app.log` обнуляються (денний ліміт витрат та історія запитів не зберігаються між рестартами). Для production-збереження потрібен Render Disk або зовнішнє сховище. База знань (`29` документів і `29` векторів) та джерела новин ініціалізуються автоматично з коду при старті.
> 3. **Проксі:** якщо сервіс працює за двома проксі (наприклад, Cloudflare + Render), задайте `TRUST_PROXY_HOPS=2`.

---

## 🧪 Запуск тестів

```powershell
python -m pytest -v
```

Усі офлайн-тести (включно з повним відтворенням 21/21 кейсів із `tests/recordings/coach/`) не потребують мережі й API-ключа. Живий тест: `$env:LIVE_TESTS="1"; python -m pytest -k live`.

---

## 🔌 Режими провайдера (`.env`)

| `LLM_PROVIDER` | Що відбувається |
| :-- | :-- |
| `mock` | Детерміновані відповіді й ембедінги без ключа й мережі. |
| `gemini` | Справжня модель (`gemini-3.5-flash-lite` / `gemini-3.1-flash-lite` + `gemini-embedding-001`), потрібен `LLM_API_KEY`. |
| `recorded` | Відтворення реальних записів із `tests/recordings/coach/` (`RECORD_MODE=replay`) або запис нових (`record`). |

---

## 📊 Оцінювання якості, незалежний LLM-суддя та аналіз журналу

```powershell
# Живий прогін 21 кейсу ×2 зі збереженням усіх повних відповідей
python -m eval.run --k 2 --delay 3.5 --label v3-check --log-file logs/eval-v3.log

# Незалежний LLM-as-a-Judge на іншій моделі + 3 негативні калібрувальні дефекти
python -m eval.judge --run eval/runs/v3-gemini-3.5-flash-lite-replay.json --model gemini-3.1-flash-lite --all-attempts --calibrate

# Бенчмарк RAG на 68 запитах (24 core + 24 independent + 20 holdout)
python -m eval.rag_eval --live

# Аналіз затримок (gateway + embeddings), повторів і витрат
python -m eval.analyze --log logs/eval-v3.log
```
