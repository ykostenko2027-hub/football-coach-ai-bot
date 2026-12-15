import asyncio
import html
from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    Message,
    ReplyKeyboardMarkup,
)
from app.gateway import LLMGateway
from app.models import AppError, CoachRequest, CoachResponse
from app.news import CATEGORY_LABELS, FILTER_CATALOG, NewsService, UserNewsPrefs
from app.orchestration import CoachOrchestrator
from app.service import CoachService
from app.settings import Settings, load_settings
from app.storage import SQLiteStorage
from app.telemetry import TelemetryLogger

BTN_CHAT = "💬 Футбольний чат"
BTN_TRAIN = "🏋️ Тренування"
BTN_NEWS = "📰 Мої новини"
BTN_FILTERS = "⚙️ Фільтри новин"
BTN_RULES = "📖 Правила IFAB"
BTN_MOTIV = "🔥 Мотивація"

WORKOUT_PRESETS = {
    "wall15": ("🧱 М'яч + стіна (15 хв)", "Маю м'яч, стіну і 15 хвилин, хочу потренувати перший дотик і слабку ногу"),
    "drib20": ("🍼 Фішки / дриблінг (20 хв)", "Маю м'яч, 4 пляшки замість фішок і 20 хвилин на дриблінг та контроль"),
    "shot25": ("🎯 Удари по воротах (25 хв)", "Маю м'яч, ворота і 25 хвилин, хочу поставити сильний і точний удар"),
    "quick5": ("⚡ Мікро-руханка (5 хв)", "Маю рівно 5 хвилин і один м'яч, дай швидку руханку"),
}

RULE_PRESETS = {
    "offside": ("🚩 Офсайд", "Поясни правило офсайду простими словами та що таке рикошет"),
    "handball": ("✋ Гра рукою", "Коли суддя фіксує гру рукою у штрафному за правилами IFAB?"),
    "penalty": ("⚽ Пенальті", "Поясни правила пенальті, лінію воротаря та добивання від штанги"),
    "cards": ("🟥 Картки / DOGSO", "За які фоли дають жовту, а за які червону картку у штрафному?"),
    "var": ("📺 VAR і гол", "У яких випадках втручається VAR і коли м'яч вважається голом?"),
    "restarts": ("🧤 Аут і пас воротарю", "Поясни правила ауту, удару від воріт та пасу назад воротарю"),
}

MOTIV_PRESETS = {
    "klopp": ("🔥 Юрген Клопп", "Налаштуй мене на матч у стилі Юргена Клоппа!"),
    "pep": ("🧠 Пеп Гвардіола", "Налаштуй мене на матч у стилі Пепа Гвардіоли!"),
    "carlo": ("🤨 Карло Анчелотті", "Налаштуй мене на матч у стилі Карло Анчелотті!"),
    "loban": ("⚡ Валерій Лобановський", "Налаштуй мене на матч у стилі Валерія Лобановського!"),
}


def main_reply_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text=BTN_CHAT), KeyboardButton(text=BTN_TRAIN)],
            [KeyboardButton(text=BTN_NEWS), KeyboardButton(text=BTN_FILTERS)],
            [KeyboardButton(text=BTN_RULES), KeyboardButton(text=BTN_MOTIV)],
        ],
        resize_keyboard=True,
        is_persistent=True,
    )


def presets_keyboard(prefix: str, presets: dict[str, tuple[str, str]]) -> InlineKeyboardMarkup:
    buttons = [
        InlineKeyboardButton(text=label, callback_data=f"{prefix}:{key}")
        for key, (label, _) in presets.items()
    ]
    rows = [buttons[i : i + 2] for i in range(0, len(buttons), 2)]
    return InlineKeyboardMarkup(inline_keyboard=rows)


def answer_actions_keyboard(request_id: str, confirmed: bool = False) -> InlineKeyboardMarkup:
    row = [InlineKeyboardButton(text="🔄 Інший варіант", callback_data=f"retry:{request_id}")]
    if not confirmed:
        row.append(InlineKeyboardButton(text="✅ Зберегти", callback_data=f"confirm:{request_id}"))
    return InlineKeyboardMarkup(inline_keyboard=[row])


def filter_categories_keyboard(prefs: UserNewsPrefs) -> InlineKeyboardMarkup:
    rows = [
        [
            InlineKeyboardButton(
                text=f"{CATEGORY_LABELS['countries']} ({len(prefs.countries)})",
                callback_data="fcat:countries",
            ),
            InlineKeyboardButton(
                text=f"{CATEGORY_LABELS['leagues']} ({len(prefs.leagues)})",
                callback_data="fcat:leagues",
            ),
        ],
        [
            InlineKeyboardButton(
                text=f"{CATEGORY_LABELS['clubs']} ({len(prefs.clubs)})",
                callback_data="fcat:clubs",
            ),
            InlineKeyboardButton(
                text=f"{CATEGORY_LABELS['players']} ({len(prefs.players)})",
                callback_data="fcat:players",
            ),
        ],
        [
            InlineKeyboardButton(text="➕ Додати свій тег", callback_data="fcustom:add"),
            InlineKeyboardButton(text="🗑 Скинути все", callback_data="freset:all"),
        ],
        [
            InlineKeyboardButton(text="📡 Джерела новин", callback_data="nsrc:list"),
            InlineKeyboardButton(text="📰 Показати новини", callback_data="news:show"),
        ],
    ]
    return InlineKeyboardMarkup(inline_keyboard=rows)


def filter_items_keyboard(category: str, prefs: UserNewsPrefs) -> InlineKeyboardMarkup:
    selected = set(getattr(prefs, category, []))
    options = list(FILTER_CATALOG.get(category, {}).keys())
    buttons = []
    for idx, label in enumerate(options):
        mark = "✅" if label in selected else "⬜"
        buttons.append(
            InlineKeyboardButton(text=f"{mark} {label}", callback_data=f"ftog:{category}:{idx}")
        )
    rows = [buttons[i : i + 2] for i in range(0, len(buttons), 2)]
    rows.append(
        [
            InlineKeyboardButton(text="⬅️ Категорії", callback_data="fmenu:root"),
            InlineKeyboardButton(text="📰 Новини", callback_data="news:show"),
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def news_footer_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="🔄 Інші / Оновити", callback_data="news:next"),
                InlineKeyboardButton(text="⚙️ Фільтри", callback_data="fmenu:root"),
            ],
            [
                InlineKeyboardButton(text="📡 Достовірні джерела", callback_data="nsrc:list"),
            ],
        ]
    )


def format_sources_message(sources: list[dict]) -> str:
    lines = ["📡 <b>База достовірних новинних джерел:</b>\n"]
    for s in sources:
        url = html.escape(s.get("url", ""), quote=True)
        name = html.escape(s["name"])
        lines.append(
            f'✅ <a href="{url}"><b>{name}</b></a> — {html.escape(s["region"])} <i>({html.escape(s["trust_tier"])})</i>'
        )
    lines.append(
        "\nБот збирає новини виключно з цих перевірених джерел, а ШІ перекладає їх українською й готує короткий дайджест."
    )
    return "\n".join(lines)


def format_filters_summary(prefs: UserNewsPrefs) -> str:
    chosen = prefs.all_selected_labels()
    if not chosen:
        return (
            "⚙️ <b>Налаштування фільтрів новин</b>\n\n"
            "Зараз фільтри не вибрані — показуються головні світові та українські новини футболу.\n"
            "Обери категорію нижче, щоб стежити лише за тим, що тобі цікаво:"
        )
    lines = ["⚙️ <b>Твої активні фільтри новин:</b>"]
    if prefs.countries:
        lines.append(f"🌍 Країни: {html.escape(', '.join(prefs.countries))}")
    if prefs.leagues:
        lines.append(f"🏆 Ліги: {html.escape(', '.join(prefs.leagues))}")
    if prefs.clubs:
        lines.append(f"🛡 Клуби: {html.escape(', '.join(prefs.clubs))}")
    if prefs.players:
        lines.append(f"🏃 Футболісти: {html.escape(', '.join(prefs.players))}")
    if prefs.custom:
        lines.append(f"🏷 Свої теги: {html.escape(', '.join(prefs.custom))}")
    lines.append("\nНатисни на категорію, щоб змінити вибір:")
    return "\n".join(lines)


def format_news_message(news_data: dict) -> str:
    items = news_data.get("items", [])
    filters = news_data.get("filters", {})
    all_tags = (
        filters.get("countries", [])
        + filters.get("leagues", [])
        + filters.get("clubs", [])
        + filters.get("players", [])
        + filters.get("custom", [])
    )
    header = "📰 <b>Свіжі футбольні новини</b>"
    if all_tags:
        header += f"\n🎯 Фільтр: <i>{html.escape(', '.join(all_tags))}</i>"
    ai_digest = news_data.get("ai_digest")
    if ai_digest:
        header += f"\n\n🤖 <i>{html.escape(ai_digest)}</i>"
    if not items:
        return (
            f"{header}\n\n"
            "За твоїми фільтрами поки не знайдено свіжих новин. "
            "Спробуй додати ще теги або скинути фільтри."
        )
    blocks = [header]
    for i, item in enumerate(items, 1):
        title = html.escape(item.get("title", ""))
        link = html.escape(item.get("link", ""), quote=True)
        src = html.escape(item.get("source", ""))
        summary = html.escape(item.get("summary", ""))
        tags = item.get("matched_tags") or []
        tag_line = f"\n🏷 <i>{html.escape(', '.join(tags))}</i>" if tags else ""
        title_html = f'<a href="{link}">{title}</a>' if link else title
        short_sum = f"\n{summary[:140]}..." if len(summary) > 140 else (f"\n{summary}" if summary else "")
        blocks.append(f"\n<b>{i}.</b> {title_html} <i>({src})</i>{tag_line}{short_sum}")
    return "\n".join(blocks)


def format_coach_reply(resp: CoachResponse) -> str:
    if resp.blocked_by_guardrail:
        return f"🛑 <b>Застереження безпеки</b>\n\n{html.escape(resp.system_message or '')}"

    out = resp.output
    if not out:
        return html.escape(resp.system_message or "Відповідь відсутня.")

    if out.missing_info:
        body = f"❓ <b>Уточни, будь ласка:</b>\n{html.escape(out.missing_info)}"
    elif out.mode == "training" and out.workout_plan:
        p = out.workout_plan
        parts = [
            f"⚽ <b>{html.escape(p.title)}</b>",
            f"⏱ <b>Час:</b> {p.total_minutes} хв | 🎯 <b>Фокус:</b> {html.escape(p.target_skill)}",
            f"🎒 <b>Інвентар:</b> {html.escape(', '.join(p.equipment_needed))}",
            f"\n1️⃣ <b>Розминка ({p.warmup.duration_minutes} хв):</b> {html.escape(p.warmup.description)}",
        ]
        for dr in p.drills:
            parts.append(
                f"▶ <b>Вправа {dr.order} ({dr.duration_minutes} хв):</b> {html.escape(dr.name)}\n"
                f"<i>💡 {html.escape(dr.technique_tip)}</i>"
            )
        parts.append(
            f"🧘 <b>Заминка ({p.cooldown.duration_minutes} хв):</b> {html.escape(p.cooldown.description)}"
        )
        parts.append(f"\n⚠️ <i>{html.escape(p.safety_note)}</i>")
        body = "\n".join(parts)
    elif out.mode == "rule_explanation" and out.rule_explanation:
        r = out.rule_explanation
        body = (
            f"📖 <b>{html.escape(r.topic)}</b>\n\n"
            f"⚖️ <b>IFAB:</b> {html.escape(r.official_ifab_rule)}\n\n"
            f"💡 <b>Простими словами:</b> {html.escape(r.simple_analogy)}"
        )
    elif out.mode == "motivation" and out.motivation:
        m = out.motivation
        body = (
            f"🔥 <b>Налаштування від {html.escape(m.coach_persona)}</b>\n\n"
            f"{html.escape(m.speech)}\n\n"
            f"🏆 <b>«{html.escape(m.focus_slogan)}»</b>"
        )
    else:
        body = f"⚽ {html.escape(out.answer or '')}"

    src_lines = ""
    if resp.sources:
        names = ", ".join(html.escape(s.title) for s in resp.sources[:2])
        src_lines = f"\n\n📚 <i>База знань: {names}</i>"
    if "kb_ungrounded" in resp.checks:
        src_lines += "\n⚠️ <i>Примітка: наведене правило не підтверджено знайденими фрагментами бази знань.</i>"

    status_tag = " | ✅ збережено" if resp.confirmed else ""
    cache_tag = " | ⚡ кеш" if resp.cached else ""
    footer = f"\n<code>{html.escape(resp.provider_kind)}{cache_tag}{status_tag} | {resp.latency_ms} мс</code>"
    return f"{body}{src_lines}{footer}"


def _summarize_response(resp: CoachResponse) -> str:
    out = resp.output
    if not out:
        return ""
    if out.mode == "training" and out.workout_plan:
        drills = ", ".join(d.name for d in out.workout_plan.drills)
        return f"{out.workout_plan.title}: {drills}"
    if out.mode == "motivation" and out.motivation:
        return f"{out.motivation.coach_persona}: {out.motivation.speech[:160]} | {out.motivation.focus_slogan}"
    if out.mode == "rule_explanation" and out.rule_explanation:
        return f"{out.rule_explanation.topic}: {out.rule_explanation.simple_analogy[:140]}"
    return (out.answer or "")[:180]


def build_router(coach_service: CoachService, news_service: NewsService) -> Router:
    router = Router()
    awaiting_custom_tag: set[str] = set()
    last_queries: dict[str, tuple[str, int, str]] = {}
    news_offsets: dict[str, int] = {}

    async def answer_football_query(
        target_msg: Message,
        user_id: str,
        text: str,
        bypass_cache: bool = False,
        variant: int = 0,
        previous_summary: str | None = None,
    ) -> None:
        try:
            resp = coach_service.handle_ask(
                CoachRequest(
                    user_text=text,
                    bypass_cache=bypass_cache,
                    variant=variant,
                    previous_summary=previous_summary,
                ),
                client_id=f"tg:{user_id}",
            )
            last_queries[resp.request_id] = (text, variant, _summarize_response(resp))
            kb = None if resp.blocked_by_guardrail else answer_actions_keyboard(resp.request_id, resp.confirmed)
            await target_msg.answer(format_coach_reply(resp), reply_markup=kb)
        except AppError as err:
            await target_msg.answer(f"⚠️ <b>Помилка:</b> {html.escape(err.message)}")
        except ValueError:
            await target_msg.answer("Напиши хоча б 2 символи, щоб я зрозумів твоє футбольне питання ⚽")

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
        data = news_service.get_news(uid, limit=6)
        await message.answer(
            format_news_message(data),
            reply_markup=news_footer_keyboard(),
            disable_web_page_preview=True,
        )

    @router.message(Command("filters"))
    @router.message(F.text == BTN_FILTERS)
    async def show_filters(message: Message) -> None:
        uid = str(message.from_user.id)
        awaiting_custom_tag.discard(uid)
        prefs = news_service.get_prefs(uid)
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
        prefs = news_service.get_prefs(uid)
        await cb.message.edit_text(
            format_filters_summary(prefs),
            reply_markup=filter_categories_keyboard(prefs),
        )
        await cb.answer()

    @router.callback_query(F.data.startswith("fcat:"))
    async def cb_filter_cat(cb: CallbackQuery) -> None:
        uid = str(cb.from_user.id)
        cat = cb.data.split(":", 1)[1]
        prefs = news_service.get_prefs(uid)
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
            prefs = news_service.toggle_filter(uid, cat, options[idx])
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
        prefs = news_service.reset_prefs(uid)
        await cb.message.edit_text(
            format_filters_summary(prefs),
            reply_markup=filter_categories_keyboard(prefs),
        )
        await cb.answer("Усі фільтри скинуто")

    @router.callback_query(F.data == "news:show")
    async def cb_show_news(cb: CallbackQuery) -> None:
        uid = str(cb.from_user.id)
        news_offsets[uid] = 0
        data = news_service.get_news(uid, limit=6, offset=0)
        await cb.message.answer(
            format_news_message(data),
            reply_markup=news_footer_keyboard(),
            disable_web_page_preview=True,
        )
        await cb.answer()

    @router.callback_query(F.data == "news:next")
    async def cb_next_news(cb: CallbackQuery) -> None:
        uid = str(cb.from_user.id)
        next_off = news_offsets.get(uid, 0) + 6
        news_offsets[uid] = next_off
        data = news_service.get_news(uid, limit=6, offset=next_off, refresh=True)
        await cb.message.answer(
            format_news_message(data),
            reply_markup=news_footer_keyboard(),
            disable_web_page_preview=True,
        )
        await cb.answer("Новини оновлено 🔄")

    @router.callback_query(F.data == "nsrc:list")
    async def cb_list_sources(cb: CallbackQuery) -> None:
        sources = news_service.list_sources(only_enabled=True)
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
        try:
            resp = coach_service.confirm_response(rid)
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
            prefs = news_service.add_custom_tag(uid, text)
            await message.answer(
                f"✅ Тег <b>{html.escape(text)}</b> додано!\n\n{format_filters_summary(prefs)}",
                reply_markup=filter_categories_keyboard(prefs),
            )
            return
        await answer_football_query(message, uid, text)

    return router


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

    bot = Bot(
        token=cfg.telegram_bot_token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dp = Dispatcher()
    dp.include_router(build_router(coach_service, news_service))
    return bot, dp


async def run_polling() -> None:
    bot, dp = create_bot_runtime()
    me = await bot.get_me()
    print(f"Bot @{me.username} started! Open Telegram and send /start")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(run_polling())
