"""Telegram keyboards and preset menus."""

from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
)
from app.news import CATEGORY_LABELS, FILTER_CATALOG, UserNewsPrefs

BTN_CHAT = "💬 Футбольний чат"
BTN_TRAIN = "🏋️ Тренування"
BTN_NEWS = "📰 Мої новини"
BTN_FILTERS = "⚙️ Фільтри новин"
BTN_RULES = "📖 Правила IFAB"
BTN_MOTIV = "🔥 Мотивація"

WORKOUT_PRESETS: dict[str, tuple[str, str]] = {
    "wall15": ("🧱 М'яч + стіна (15 хв)", "Маю м'яч, стіну і 15 хвилин, хочу потренувати перший дотик і слабку ногу"),
    "drib20": ("🍼 Фішки / дриблінг (20 хв)", "Маю м'яч, 4 пляшки замість фішок і 20 хвилин на дриблінг та контроль"),
    "shot25": ("🎯 Удари по воротах (25 хв)", "Маю м'яч, ворота і 25 хвилин, хочу поставити сильний і точний удар"),
    "quick5": ("⚡ Мікро-руханка (5 хв)", "Маю рівно 5 хвилин і один м'яч, дай швидку руханку"),
}

RULE_PRESETS: dict[str, tuple[str, str]] = {
    "offside": ("🚩 Офсайд", "Поясни правило офсайду простими словами та що таке рикошет"),
    "handball": ("✋ Гра рукою", "Коли суддя фіксує гру рукою у штрафному за правилами IFAB?"),
    "penalty": ("⚽ Пенальті", "Поясни правила пенальті, лінію воротаря та добивання від штанги"),
    "cards": ("🟥 Картки / DOGSO", "За які фоли дають жовту, а за які червону картку у штрафному?"),
    "var": ("📺 VAR і гол", "У яких випадках втручається VAR і коли м'яч вважається голом?"),
    "restarts": ("🧤 Аут і пас воротарю", "Поясни правила ауту, удару від воріт та пасу назад воротарю"),
}

MOTIV_PRESETS: dict[str, tuple[str, str]] = {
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
