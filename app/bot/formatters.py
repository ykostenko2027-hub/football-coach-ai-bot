"""HTML message formatters for Telegram responses."""

import html
from app.models import CoachResponse
from app.news import UserNewsPrefs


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
            reps = f" ({html.escape(dr.reps_or_intensity)})" if dr.reps_or_intensity else ""
            parts.append(
                f"▶ <b>Вправа {dr.order} ({dr.duration_minutes} хв):</b> {html.escape(dr.name)}{reps}\n"
                f"<i>💡 {html.escape(dr.technique_tip)}</i>"
            )
        parts.append(
            f"🧘 <b>Заминка ({p.cooldown.duration_minutes} хв):</b> {html.escape(p.cooldown.description)}"
        )
        parts.append(f"\n⚠️ <i>{html.escape(p.safety_note)}</i>")
        body = "\n".join(parts)
    elif out.mode == "rule_explanation" and out.rule_explanation:
        r = out.rule_explanation
        verdict = (
            f"\n\n🎯 <b>Вердикт:</b> {html.escape(r.verdict_on_user_situation)}"
            if r.verdict_on_user_situation
            else ""
        )
        body = (
            f"📖 <b>{html.escape(r.topic)}</b>\n\n"
            f"⚖️ <b>IFAB:</b> {html.escape(r.official_ifab_rule)}\n\n"
            f"💡 <b>Простими словами:</b> {html.escape(r.simple_analogy)}{verdict}"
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
    if "rag_lexical_degraded" in resp.checks:
        src_lines += "\nℹ️ <i>Примітка: семантичний пошук тимчасово недоступний — використано лексичний пошук.</i>"

    status_tag = " | ✅ збережено" if resp.confirmed else ""
    cache_tag = " | ⚡ кеш" if resp.cached else ""
    footer = f"\n<code>{html.escape(resp.provider_kind)}{cache_tag}{status_tag} | {resp.latency_ms} мс</code>"
    return f"{body}{src_lines}{footer}"


def summarize_response(resp: CoachResponse) -> str:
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


_summarize_response = summarize_response
