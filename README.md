# Кишеньковий футбольний тренер та експерт (Pocket Football Coach)

AI-асистент для футболістів-аматорів: генерація персональних тренувань під наявний інвентар, розбір правил IFAB та налаштування на гру.

---

## 📂 Структура проєкту

* [`app/`](app/) — серверна частина (FastAPI + aiogram 3): контролер, сервіс, оркестрація, гібридний RAG (17 правил IFAB + `gemini-embedding-001`), шлюз, провайдери (`mock` / `recorded` / `gemini`), новини, SQLite-сховище, телеметрія.
* [`tests/`](tests/) — автотести (`pytest`) та реальні записи `tests/recordings/coach/`.
* [`docs/passport.md`](docs/passport.md) — паспорт проєкту.
* [`docs/architecture.md`](docs/architecture.md), [`docs/api.md`](docs/api.md), [`docs/adr.md`](docs/adr.md) — архітектура, контракти й рішення (ADR).
* [`docs/measurements.md`](docs/measurements.md) — реальні вимірювання Gemini, порівняння `v1 → v2` та оцінка RAG.
* [`docs/ui-states.md`](docs/ui-states.md), [`docs/reliability.md`](docs/reliability.md) — стани інтерфейсу (ПР17) та карта надійності, кешування й збоїв (ПР18).
* [`docs/backlog.md`](docs/backlog.md) — план розробки (ПР14–ПР20).
* [`eval/cases.json`](eval/cases.json) — 18 прикладів для оцінювання + `eval/rag_eval.py` (24 запити).
* [`Dockerfile`](Dockerfile), [`docker-compose.yml`](docker-compose.yml) — контейнеризація API та Telegram-бота (ПР20).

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
3. Запустіть Telegram-бота (потрібен `TELEGRAM_BOT_TOKEN` у `.env` від `@BotFather`):
   ```powershell
   python run_bot.py
   ```
4. Або запустіть веб-сервер (API + веб-чат):
   ```powershell
   uvicorn app.main:app --reload
   ```
   Відкрийте у браузері: `http://127.0.0.1:8000` (або перевірте `http://127.0.0.1:8000/api/health`).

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

## 🧪 Запуск тестів

```powershell
python -m pytest -v
```

Тести не ходять у мережу. Живий тест: `$env:LIVE_TESTS="1"; python -m pytest -k live`.

---

## 🔌 Режими провайдера (`.env`)

| `LLM_PROVIDER` | Що відбувається |
| :-- | :-- |
| `mock` | Заготовлені відповіді, без ключа й мережі. |
| `gemini` | Справжня модель (`gemini-3.5-flash-lite` за замовчуванням), потрібен `LLM_API_KEY`. |
| `recorded` | Відповіді з `tests/recordings/coach/` (`RECORD_MODE=replay`) або запис нових (`record`). |

## 📊 Прогін набору прикладів та аналіз журналу

```powershell
python -m eval.run --k 3
python -m eval.analyze --log logs/app.log
```
Результат прогону — `eval/runs/<мітка>.json` зі зведенням за видами.
