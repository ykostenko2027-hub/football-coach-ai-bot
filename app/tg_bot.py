"""Backward-compatible facade for app.bot."""

import asyncio
from app.bot import (
    BTN_CHAT,
    BTN_FILTERS,
    BTN_MOTIV,
    BTN_NEWS,
    BTN_RULES,
    BTN_TRAIN,
    MOTIV_PRESETS,
    RULE_PRESETS,
    WORKOUT_PRESETS,
    _summarize_response,
    answer_actions_keyboard,
    build_router,
    create_bot_runtime,
    filter_categories_keyboard,
    filter_items_keyboard,
    format_coach_reply,
    format_filters_summary,
    format_news_message,
    format_sources_message,
    main_reply_keyboard,
    news_footer_keyboard,
    presets_keyboard,
    run_polling,
    summarize_response,
)

__all__ = [
    "BTN_CHAT",
    "BTN_FILTERS",
    "BTN_MOTIV",
    "BTN_NEWS",
    "BTN_RULES",
    "BTN_TRAIN",
    "MOTIV_PRESETS",
    "RULE_PRESETS",
    "WORKOUT_PRESETS",
    "_summarize_response",
    "answer_actions_keyboard",
    "build_router",
    "create_bot_runtime",
    "filter_categories_keyboard",
    "filter_items_keyboard",
    "format_coach_reply",
    "format_filters_summary",
    "format_news_message",
    "format_sources_message",
    "main_reply_keyboard",
    "news_footer_keyboard",
    "presets_keyboard",
    "run_polling",
    "summarize_response",
]

if __name__ == "__main__":
    asyncio.run(run_polling())
