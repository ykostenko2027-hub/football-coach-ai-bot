import json
from pathlib import Path
from app.models import KnowledgeHit

PROMPT_DIR = Path(__file__).resolve().parent.parent.parent / "prompts" / "coach"
QUOTES_FILE = Path(__file__).resolve().parent.parent / "coach_quotes.json"
PROMPT_VERSION = "v1"
USER_TEXT_BUDGET_CHARS = 500
KB_BUDGET_CHARS = 1400


def load_coach_quotes() -> dict:
    if not QUOTES_FILE.exists():
        return {}
    return json.loads(QUOTES_FILE.read_text(encoding="utf-8"))


def build_coach_style_block(user_text: str, variant: int = 0) -> str:
    quotes_db = load_coach_quotes()
    if not quotes_db:
        return ""
    t = user_text.lower()
    chosen = quotes_db.get("klopp")
    for entry in quotes_db.values():
        if any(a in t for a in entry.get("aliases", [])):
            chosen = entry
            break
    if not chosen:
        return ""
    all_q = chosen.get("quotes", [])
    anchor = all_q[variant % len(all_q)] if all_q else ""
    lines = [
        f"База реальних цитат тренера {chosen['persona']}:",
        f"Стиль: {chosen['style']}",
    ]
    for q in all_q:
        lines.append(f'- «{q}»')
    lines.append(
        f"Завдання для варіанту #{variant + 1}: проаналізуй стиль цих цитат і або органічно вплети/процитуй фразу «{anchor}», або згенеруй нову яскраву мотиваційну промову в точно такому ж стилі {chosen['persona']}."
    )
    return "\n".join(lines)


def load_prompt(version: str = PROMPT_VERSION) -> tuple[dict[str, str], str]:
    content = (PROMPT_DIR / f"{version}.md").read_text(encoding="utf-8")
    _, header, body = content.split("---", 2)
    meta = {}
    for line in header.strip().splitlines():
        k, v = line.split(":", 1)
        meta[k.strip()] = v.strip().strip('"')
    return meta, body.strip()


def format_kb_section(
    kb_hits: list[KnowledgeHit] | None = None,
    detected_intent: str | None = None,
    live_facts: list[str] | None = None,
    coach_style_block: str = "",
    variant: int = 0,
    previous_summary: str | None = None,
) -> str:
    if not kb_hits and not detected_intent and not live_facts and not coach_style_block and variant == 0:
        return ""
    lines = []
    if detected_intent:
        lines.append(f"\nВизначений намір запиту (intent): {detected_intent}")
    if coach_style_block:
        lines.append(coach_style_block)
    if live_facts:
        lines.append("Актуальні футбольні факти:")
        for fact in live_facts:
            lines.append(f"- {fact}")
    if kb_hits:
        lines.append("Перевірені факти з бази знань:")
        used = 0
        for h in kb_hits:
            chunk = f"- [{h.doc_id}] {h.title}: {h.snippet}"
            if h.analogy:
                chunk += f" (Аналогія: {h.analogy})"
            if used + len(chunk) > KB_BUDGET_CHARS:
                break
            lines.append(chunk)
            used += len(chunk)
    if variant > 0:
        prev = f" Попередній варіант (НЕ повторюй його!): {previous_summary[:260]}" if previous_summary else ""
        lines.append(
            f"ВАЖЛИВО (Варіант #{variant + 1}): користувач натиснув «Інший варіант». "
            f"Дай ЗОВСІМ ІНШИЙ результат — інші вправи / іншу цитату й формулювання / додаткові цікаві факти.{prev}"
        )
    return "\n".join(lines) + "\n"


def render_prompt(
    body: str,
    user_text: str,
    kb_hits: list[KnowledgeHit] | None = None,
    detected_intent: str | None = None,
    live_facts: list[str] | None = None,
    coach_style_block: str = "",
    variant: int = 0,
    previous_summary: str | None = None,
) -> str:
    safe = user_text.replace("<<<", "").replace(">>>", "")[:USER_TEXT_BUDGET_CHARS].strip()
    kb_block = format_kb_section(
        kb_hits,
        detected_intent,
        live_facts,
        coach_style_block=coach_style_block,
        variant=variant,
        previous_summary=previous_summary,
    )
    rendered = body.replace("{{ kb_section }}", kb_block)
    return rendered.replace("{{ user_text }}", safe)
