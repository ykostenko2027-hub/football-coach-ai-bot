"""Telegram router handlers and bot runtime bootstrapping."""

import asyncio
from collections import OrderedDict
import html
from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.filters import Command, CommandStart
from aiogram.types import CallbackQuery, Message
from app.bot.formatters import (
    format_coach_reply,
    format_filters_summary,
    format_news_message,
    format_sources_message,
    summarize_response,
)
from app.bot.keyboards import (
    BTN_CHAT,
    BTN_FILTERS,
    BTN_MOTIV,
    BTN_NEWS,
    BTN_RULES,
    BTN_TRAIN,
    MOTIV_PRESETS,
    RULE_PRESETS,
    WORKOUT_PRESETS,
    answer_actions_keyboard,
    filter_categories_keyboard,
    filter_items_keyboard,
    main_reply_keyboard,
    news_footer_keyboard,
    presets_keyboard,
)
from app.coach import CoachOrchestrator
from app.gateway import LLMGateway
from app.models import AppError, CoachRequest
from app.news import CATEGORY_LABELS, FILTER_CATALOG, NewsService
from app.service import ClientRateLimiter, CoachService
from app.settings import Settings, load_settings
from app.storage import SQLiteStorage
from app.telemetry import TelemetryLogger

MAX_REMEMBERED_QUERIES = 500
MAX_NEWS_OFFSETS = 1000


def build_router(
    coach_service: CoachService,
    news_service: NewsService,
    news_rate_limiter: ClientRateLimiter | None = None,
) -> Router:
    router = Router()
    awaiting_custom_tag: set[str] = set()
    last_queries: OrderedDict[str, tuple[str, int, str]] = OrderedDict()
    news_offsets: OrderedDict[str, int] = OrderedDict()
    limiter = news_rate_limiter or ClientRateLimiter(
        coach_service.settings.rate_limit_per_min if getattr(coach_service, "settings", None) else 20
    )

    def remember_query(request_id: str, value: tuple[str, int, str]) -> None:
        last_queries[request_id] = value
        last_queries.move_to_end(request_id)
        while len(last_queries) > MAX_REMEMBERED_QUERIES:
            last_queries.popitem(last=False)

    def set_news_offset(uid: str, offset: int) -> None:
        news_offsets[uid] = offset
        news_offsets.move_to_end(uid)
        while len(news_offsets) > MAX_NEWS_OFFSETS:
            news_offsets.popitem(last=False)

    async def answer_football_query(
        target_msg: Message,
        user_id: str,
        text: str,
        bypass_cache: bool = False,
        variant: int = 0,
        previous_summary: str | None = None,
    ) -> None:
        try:
            req = CoachRequest(
                user_text=text,
                bypass_cache=bypass_cache,
                variant=variant,
                previous_summary=previous_summary,
            )
            resp = await asyncio.to_thread(
                coach_service.handle_ask,
                req,
                client_id=f"tg:{user_id}",
            )
            remember_query(resp.request_id, (text, variant, summarize_response(resp)))
            kb = None if resp.blocked_by_guardrail else answer_actions_keyboard(resp.request_id, resp.confirmed)
            await target_msg.answer(format_coach_reply(resp), reply_markup=kb)
        except AppError as err:
            await target_msg.answer(f"⚠️ <b>Помилка:</b> {html.escape(err.message)}")
        except ValueError:
            await target_msg.answer("Напиши хоча б 2 символи, щоб я зрозумів твоє футбольне питання ⚽")

    async def send_news_page(
        target_msg: Message,
        uid: str,
        offset: int = 0,
        refresh: bool = False,
    ) -> bool:
        try:
            limiter.check(f"tg-news:{uid}")
            data = await asyncio.to_thread(
                news_service.get_news,
                uid,
                limit=6,
                offset=offset,
                refresh=refresh,
            )
        except AppError as err:
            await target_msg.answer(f"⚠️ <b>Помилка:</b> {html.escape(err.message)}")
            return False
        await target_msg.answer(
            format_news_message(data),
            reply_markup=news_footer_keyboard(),
            disable_web_page_preview=True,
        )
        return True

    @router.message(CommandStart())
    async def cmd_start(message: Message) -> None:
        awaiting_custom_tag.discard(str(message.from_user.id))
        text = (
            "⚽ <b>Привіт! Я твій Кишеньковий футбольний тренер і експерт.</b>\n\n"
            "Ось що я вмію:\n"
            "• 💬 <b>Футбольний чат</b> — питай будь-що: коли наступний матч Реал Мадрид, який стадіон у збірної Англії, зріст Мбаппе чи тактику на полі.\n"
            "• 🏋️ <b>Тренування</b> — зберу покроковий план під твій час і інвентар.\n"
            "• 📰 <b>Новини з фільтром</b> — налаштуй країни, ліги, клуби й гравців.\n"
            "• 📖 <b>Правила IFAB</b> — розберу офсайд, гру рукою, пенальті чи VAR.\n"
            "• 🔥 <b>Мотивація</b> — налаштую на гру в стилі топ-тренерів.\n\n"
            "Обирай кнопку нижче або просто пиши питання в чат 👇"
        )
        await message.answer(text, reply_markup=main_reply_keyboard())

    @router.message(Command("news"))
    @router.message(F.text == BTN_NEWS)
    async def show_news(message: Message) -> None:
        uid = str(message.from_user.id)
        awaiting_custom_tag.discard(uid)
        await send_news_page(message, uid, offset=0, refresh=False)

    @router.message(Command("filters"))
    @router.message(F.text == BTN_FILTERS)
    async def show_filters(message: Message) -> None:
        uid = str(message.from_user.id)
        awaiting_custom_tag.discard(uid)
        prefs = await asyncio.to_thread(news_service.get_prefs, uid)
        await message.answer(
            format_filters_summary(prefs),
            reply_markup=filter_categories_keyboard(prefs),
        )

    @router.message(F.text == BTN_CHAT)
    async def show_chat_prompt(message: Message) -> None:
        awaiting_custom_tag.discard(str(message.from_user.id))
        await message.answer(
            "💬 <b>Режим вільного футбольного чату активний!</b>\n\n"
            "Просто напиши мені будь-яке футбольне питання, наприклад:\n"
            "• <i>Коли наступний матч Реал Мадрид?</i>\n"
            "• <i>Який актуальний стадіон збірної Англії?</i>\n"
            "• <i>Який зріст у Ерлінга Голанда?</i>\n"
            "• <i>Як грати центрального захисника 1 в 1?</i>"
        )

    @router.message(F.text == BTN_TRAIN)
    async def show_train_menu(message: Message) -> None:
        awaiting_custom_tag.discard(str(message.from_user.id))
        await message.answer(
            "🏋️ <b>Обери швидкий формат тренування</b> або напиши свої умови текстом (наприклад: <i>«Маю м'яч, гараж і 12 хвилин»</i>):",
            reply_markup=presets_keyboard("train", WORKOUT_PRESETS),
        )

    @router.message(F.text == BTN_RULES)
    async def show_rules_menu(message: Message) -> None:
        awaiting_custom_tag.discard(str(message.from_user.id))
        await message.answer(
            "📖 <b>Обери спірне правило IFAB</b> або опиши свій ігровий епізод у чаті:",
            reply_markup=presets_keyboard("rule", RULE_PRESETS),
        )

    @router.message(F.text == BTN_MOTIV)
    async def show_motiv_menu(message: Message) -> None:
        awaiting_custom_tag.discard(str(message.from_user.id))
        await message.answer(
            "🔥 <b>Обери тренера для налаштування перед матчем:</b>",
            reply_markup=presets_keyboard("motiv", MOTIV_PRESETS),
        )

    @router.callback_query(F.data.startswith("fmenu:"))
    async def cb_filter_menu(cb: CallbackQuery) -> None:
        uid = str(cb.from_user.id)
        prefs = await asyncio.to_thread(news_service.get_prefs, uid)
        await cb.message.edit_text(
            format_filters_summary(prefs),
            reply_markup=filter_categories_keyboard(prefs),
        )
        await cb.answer()

    @router.callback_query(F.data.startswith("fcat:"))
    async def cb_filter_cat(cb: CallbackQuery) -> None:
        uid = str(cb.from_user.id)
        cat = cb.data.split(":", 1)[1]
        prefs = await asyncio.to_thread(news_service.get_prefs, uid)
        title = CATEGORY_LABELS.get(cat, cat)
        await cb.message.edit_text(
            f"<b>{title}</b> — натискай, щоб увімкнути ✅ або вимкнути ⬜:",
            reply_markup=filter_items_keyboard(cat, prefs),
        )
        await cb.answer()

    @router.callback_query(F.data.startswith("ftog:"))
    async def cb_filter_toggle(cb: CallbackQuery) -> None:
        uid = str(cb.from_user.id)
        _, cat, idx_s = cb.data.split(":", 2)
        options = list(FILTER_CATALOG.get(cat, {}).keys())
        idx = int(idx_s)
        if 0 <= idx < len(options):
            prefs = await asyncio.to_thread(news_service.toggle_filter, uid, cat, options[idx])
            await cb.message.edit_reply_markup(reply_markup=filter_items_keyboard(cat, prefs))
        await cb.answer("Фільтр оновлено ✅")

    @router.callback_query(F.data == "fcustom:add")
    async def cb_custom_tag(cb: CallbackQuery) -> None:
        awaiting_custom_tag.add(str(cb.from_user.id))
        await cb.message.answer(
            "✏️ Напиши назву клубу, гравця, ліги або країни, яку хочеш додати до фільтра новин (наприклад: <i>Інтер</i> або <i>Судаков</i>):"
        )
        await cb.answer()

    @router.callback_query(F.data == "freset:all")
    async def cb_reset_filters(cb: CallbackQuery) -> None:
        uid = str(cb.from_user.id)
        prefs = await asyncio.to_thread(news_service.reset_prefs, uid)
        await cb.message.edit_text(
            format_filters_summary(prefs),
            reply_markup=filter_categories_keyboard(prefs),
        )
        await cb.answer("Усі фільтри скинуто")

    @router.callback_query(F.data == "news:show")
    async def cb_show_news(cb: CallbackQuery) -> None:
        uid = str(cb.from_user.id)
        set_news_offset(uid, 0)
        await send_news_page(cb.message, uid, offset=0, refresh=False)
        await cb.answer()

    @router.callback_query(F.data == "news:next")
    async def cb_next_news(cb: CallbackQuery) -> None:
        uid = str(cb.from_user.id)
        next_off = news_offsets.get(uid, 0) + 6
        set_news_offset(uid, next_off)
        ok = await send_news_page(cb.message, uid, offset=next_off, refresh=False)
        await cb.answer("Новини оновлено 🔄" if ok else "Зачекай кілька секунд")

    @router.callback_query(F.data == "nsrc:list")
    async def cb_list_sources(cb: CallbackQuery) -> None:
        sources = await asyncio.to_thread(news_service.list_sources, only_enabled=True)
        await cb.message.answer(
            format_sources_message(sources),
            reply_markup=news_footer_keyboard(),
        )
        await cb.answer()

    @router.callback_query(F.data.startswith(("train:", "rule:", "motiv:")))
    async def cb_presets(cb: CallbackQuery) -> None:
        prefix, key = cb.data.split(":", 1)
        mapping = {"train": WORKOUT_PRESETS, "rule": RULE_PRESETS, "motiv": MOTIV_PRESETS}
        entry = mapping.get(prefix, {}).get(key)
        await cb.answer("Готую відповідь...")
        if entry:
            await answer_football_query(cb.message, str(cb.from_user.id), entry[1])

    @router.callback_query(F.data.startswith("retry:"))
    async def cb_retry(cb: CallbackQuery) -> None:
        rid = cb.data.split(":", 1)[1]
        entry = last_queries.get(rid)
        await cb.answer("Генерую інший варіант...")
        if entry:
            query, prev_variant, prev_summary = entry
            await answer_football_query(
                cb.message,
                str(cb.from_user.id),
                query,
                bypass_cache=True,
                variant=prev_variant + 1,
                previous_summary=prev_summary,
            )

    @router.callback_query(F.data.startswith("confirm:"))
    async def cb_confirm(cb: CallbackQuery) -> None:
        rid = cb.data.split(":", 1)[1]
        uid = str(cb.from_user.id)
        try:
            resp = await asyncio.to_thread(coach_service.confirm_response, rid, f"tg:{uid}")
            await cb.message.edit_text(
                format_coach_reply(resp),
                reply_markup=answer_actions_keyboard(rid, confirmed=True),
            )
            await cb.answer("Збережено ✅")
        except AppError:
            await cb.answer("Запис не знайдено", show_alert=True)

    @router.message(F.text)
    async def handle_free_text(message: Message) -> None:
        uid = str(message.from_user.id)
        text = (message.text or "").strip()
        if not text:
            return
        if uid in awaiting_custom_tag:
            awaiting_custom_tag.discard(uid)
            prefs = await asyncio.to_thread(news_service.add_custom_tag, uid, text)
            await message.answer(
                f"✅ Тег <b>{html.escape(text)}</b> додано!\n\n{format_filters_summary(prefs)}",
                reply_markup=filter_categories_keyboard(prefs),
            )
            return
        await answer_football_query(message, uid, text)

    return router


def create_bot_from_services(
    token: str,
    coach_service: CoachService,
    news_service: NewsService,
    news_rate_limiter: ClientRateLimiter | None = None,
) -> tuple[Bot, Dispatcher]:
    if not token.strip():
        raise ValueError("TELEGRAM_BOT_TOKEN is required to run the Telegram bot")
    bot = Bot(
        token=token.strip(),
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dp = Dispatcher()
    dp.include_router(build_router(coach_service, news_service, news_rate_limiter=news_rate_limiter))
    return bot, dp


def create_bot_runtime(settings: Settings | None = None) -> tuple[Bot, Dispatcher]:
    cfg = settings or load_settings()
    if not cfg.telegram_bot_token:
        raise ValueError("TELEGRAM_BOT_TOKEN is required in .env to run the Telegram bot")
    telemetry = TelemetryLogger(cfg.log_file)
    storage = SQLiteStorage(cfg.db_path)
    gateway = LLMGateway(cfg, telemetry)
    orchestrator = CoachOrchestrator(cfg, gateway, telemetry)
    coach_service = CoachService(cfg, orchestrator, storage, telemetry)
    news_service = NewsService(
        db_path=cfg.db_path,
        live_enabled=cfg.news_live_enabled,
        settings=cfg,
        gateway=gateway,
        telemetry=telemetry,
    )
    news_limiter = ClientRateLimiter(cfg.rate_limit_per_min)
    return create_bot_from_services(
        cfg.telegram_bot_token,
        coach_service,
        news_service,
        news_rate_limiter=news_limiter,
    )


async def run_polling() -> None:
    bot, dp = create_bot_runtime()
    me = await bot.get_me()
    print(f"Bot @{me.username} started! Open Telegram and send /start")
    await dp.start_polling(bot)
