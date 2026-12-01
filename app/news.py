from dataclasses import dataclass, field
import json
from pathlib import Path
import re
import sqlite3
import xml.etree.ElementTree as ET
from bs4 import BeautifulSoup
import httpx
from app.cache import TTLCache
from app.settings import Settings

FILTER_CATALOG: dict[str, dict[str, list[str]]] = {
    "countries": {
        "Україна": ["україн", "упл", "збірна україн", "ukraine"],
        "Англія": ["англі", "апл", "premier league", "england"],
        "Іспанія": ["іспані", "ла ліг", "la liga", "spain"],
        "Італія": ["італі", "серія а", "serie a", "italy"],
        "Німеччина": ["німеччин", "бундесліг", "bundesliga", "germany"],
        "Франція": ["франці", "ліга 1", "ligue 1", "france"],
        "Бразилія": ["бразилі", "brazil"],
        "Аргентина": ["аргентин", "argentina"],
    },
    "leagues": {
        "Ліга чемпіонів": ["ліга чемпіон", "ліги чемпіон", "чл", "champions league", "ucl"],
        "УПЛ": ["упл", "українська прем", "прем'єр-ліг україн"],
        "АПЛ": ["апл", "premier league", "англійськ"],
        "Ла Ліга": ["ла ліг", "la liga", "прімер"],
        "Серія А": ["серія а", "серії а", "serie a"],
        "Бундесліга": ["бундесліг", "bundesliga"],
        "Ліга 1": ["ліга 1", "ліги 1", "ligue 1"],
    },
    "clubs": {
        "Реал Мадрид": ["реал мадрид", "реал ", "реала", "real madrid"],
        "Барселона": ["барселон", "барса", "barcelona"],
        "Манчестер Сіті": ["манчестер сіті", "ман сіті", "manchester city", "man city"],
        "Арсенал": ["арсенал", "arsenal"],
        "Ліверпуль": ["ліверпуль", "ливерпуль", "liverpool"],
        "Челсі": ["челсі", "челси", "chelsea"],
        "Баварія": ["баварі", "bayern"],
        "ПСЖ": ["псж", "парі сен-жермен", "psg", "paris saint"],
        "Динамо Київ": ["динамо київ", "динамо", "dynamo kyiv"],
        "Шахтар": ["шахтар", "шахтер", "shakhtar"],
    },
    "players": {
        "Мбаппе": ["мбаппе", "mbappe", "mbappé"],
        "Голанд": ["голанд", "холанд", "haaland"],
        "Мессі": ["мессі", "месси", "messi"],
        "Роналду": ["роналду", "ronaldo"],
        "Беллінгем": ["беллінгем", "беллингем", "bellingham"],
        "Вінісіус": ["вінісіус", "винисиус", "vinicius", "vinícius"],
        "Ямаль": ["ямаль", "ямал", "yamal"],
        "Довбик": ["довбик", "dovbyk"],
        "Лунін": ["лунін", "лунин", "lunin"],
        "Мудрик": ["мудрик", "mudryk"],
        "Зінченко": ["зінченко", "зинченко", "zinchenko"],
    },
}

CATEGORY_LABELS = {
    "countries": "🌍 Країни",
    "leagues": "🏆 Ліги",
    "clubs": "🛡 Клуби",
    "players": "🏃 Футболісти",
}

SOURCES_SEED_FILE = Path(__file__).resolve().parent / "news_sources.json"

FALLBACK_NEWS = [
    {
        "title": "Fabrizio Romano: Реал Мадрид планує літнє підсилення та робить ставку на Мбаппе й Беллінгема",
        "summary": "За інсайдом Фабріціо Романо, керівництво Реал Мадрид уже визначило пріоритетні позиції на трансферному ринку Ла Ліги.",
        "link": "https://www.instagram.com/fabrizioromano/",
        "source": "Fabrizio Romano (Instagram)",
        "trust_tier": "Tier 1 (Топ-інсайдер)",
        "published": "Сьогодні",
    },
    {
        "title": "Барселона та Ламін Ямаль очолюють гонку результативності в Ла Лізі",
        "summary": "Каталонський клуб демонструє високий пресинг, а молодий вінгер Ламін Ямаль відзначився черговою гольовою передачею в Іспанії.",
        "link": "https://www.espn.com/soccer/",
        "source": "ESPN FC",
        "trust_tier": "Tier 1 (Міжнародне медіа)",
        "published": "Сьогодні",
    },
    {
        "title": "АПЛ: Арсенал, Ліверпуль і Манчестер Сіті продовжують боротьбу за титул Англії",
        "summary": "Ерлінг Голанд лідирує серед бомбардирів Англійської Прем'єр-ліги, тоді як Олександр Зінченко та Арсенал готуються до ключового туру.",
        "link": "https://www.bbc.com/sport/football",
        "source": "BBC Sport Football",
        "trust_tier": "Tier 1 (Офіційне медіа)",
        "published": "Сьогодні",
    },
    {
        "title": "Українці в Європі: Довбик у Серії А, Лунін у Реал Мадрид, Мудрик у Челсі",
        "summary": "Огляд виступів гравців збірної України у топ-чемпіонатах Європи перед наступними матчами.",
        "link": "https://ua.tribuna.com/uk/",
        "source": "Tribuna.com Україна",
        "trust_tier": "Tier 1 (Україна)",
        "published": "Сьогодні",
    },
    {
        "title": "УПЛ: Динамо Київ та Шахтар готуються до центральних поєдинків чемпіонату України",
        "summary": "Лідери Української Прем'єр-ліги проводять підготовку до вирішальної серії турів УПЛ та єврокубків.",
        "link": "https://sport.ua/uk",
        "source": "Sport.ua",
        "trust_tier": "Tier 1 (Україна)",
        "published": "Сьогодні",
    },
    {
        "title": "Бундесліга та Ліга 1: Баварія і ПСЖ впевнено перемагають напередодні Ліги чемпіонів",
        "summary": "Мюнхенська Баварія та французький ПСЖ провели ротацію складу перед матчами Ліги чемпіонів.",
        "link": "https://www.skysports.com/football",
        "source": "Sky Sports Football",
        "trust_tier": "Tier 1 (Трансфери й АПЛ)",
        "published": "Сьогодні",
    },
]


@dataclass
class UserNewsPrefs:
    user_id: str
    countries: list[str] = field(default_factory=list)
    leagues: list[str] = field(default_factory=list)
    clubs: list[str] = field(default_factory=list)
    players: list[str] = field(default_factory=list)
    custom: list[str] = field(default_factory=list)

    def all_selected_labels(self) -> list[str]:
        return self.countries + self.leagues + self.clubs + self.players + self.custom

    def to_dict(self) -> dict:
        return {
            "user_id": self.user_id,
            "countries": self.countries,
            "leagues": self.leagues,
            "clubs": self.clubs,
            "players": self.players,
            "custom": self.custom,
        }


UK_TO_EN = {
    "а": "a", "б": "b", "в": "v", "г": "h", "ґ": "g", "д": "d", "е": "e",
    "є": "ye", "ж": "zh", "з": "z", "и": "y", "і": "i", "ї": "yi", "й": "y",
    "к": "k", "л": "l", "м": "m", "н": "n", "о": "o", "п": "p", "р": "r",
    "с": "s", "т": "t", "у": "u", "ф": "f", "х": "kh", "ц": "ts", "ч": "ch",
    "ш": "sh", "щ": "shch", "ь": "", "ю": "yu", "я": "ya", "ы": "y", "э": "e",
}


def transliterate_to_latin(text: str) -> str:
    return "".join(UK_TO_EN.get(ch, ch) for ch in text.lower())


def clean_html(raw: str) -> str:
    if not raw:
        return ""
    text = BeautifulSoup(raw, "html.parser").get_text(" ", strip=True)
    return re.sub(r"\s+", " ", text).strip()


def parse_rss_xml(xml_text: str, source_name: str, limit: int = 20) -> list[dict]:
    items: list[dict] = []
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return items
    for node in root.findall(".//item")[:limit]:
        title = clean_html(node.findtext("title") or "")
        link = (node.findtext("link") or "").strip()
        desc = clean_html(node.findtext("description") or "")
        pub = (node.findtext("pubDate") or "").strip()
        if title:
            items.append(
                {
                    "title": title,
                    "summary": desc[:240],
                    "link": link,
                    "source": source_name,
                    "published": pub[:22] if pub else "Сьогодні",
                }
            )
    return items


def parse_html_headlines(html_text: str, base_url: str, source_name: str, limit: int = 15) -> list[dict]:
    items: list[dict] = []
    soup = BeautifulSoup(html_text, "html.parser")
    seen: set[str] = set()
    for a in soup.find_all("a", href=True):
        title = re.sub(r"\s+", " ", a.get_text(" ", strip=True)).strip()
        href = a["href"].strip()
        if len(title) < 28 or len(title) > 180:
            continue
        if not any(seg in href for seg in ("/news/", "/football/", "/uk/")):
            continue
        full_link = href if href.startswith("http") else f"{base_url.rstrip('/')}/{href.lstrip('/')}"
        key = title.lower()[:60]
        if key in seen:
            continue
        seen.add(key)
        items.append(
            {
                "title": title,
                "summary": "",
                "link": full_link,
                "source": source_name,
                "published": "Сьогодні",
            }
        )
        if len(items) >= limit:
            break
    return items


class NewsService:
    def __init__(
        self,
        db_path: str = "data/coach.db",
        live_enabled: bool = True,
        settings: Settings | None = None,
    ) -> None:
        self.db_path = db_path
        self.live_enabled = live_enabled
        self.settings = settings
        self.cache = TTLCache(ttl_s=300)
        self._init_table()

    def _connect(self) -> sqlite3.Connection:
        if self.db_path != ":memory:":
            parent = Path(self.db_path).parent
            if parent:
                parent.mkdir(parents=True, exist_ok=True)
        return sqlite3.connect(self.db_path, check_same_thread=False)

    def _init_table(self) -> None:
        conn = self._connect()
        try:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS user_news_prefs (
                    user_id TEXT PRIMARY KEY,
                    prefs_json TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS news_sources (
                    source_id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    url TEXT NOT NULL,
                    feed_url TEXT NOT NULL DEFAULT '',
                    kind TEXT NOT NULL DEFAULT 'rss',
                    region TEXT NOT NULL,
                    trust_tier TEXT NOT NULL,
                    enabled INTEGER NOT NULL DEFAULT 1
                )
                """
            )
            for col_def in ("feed_url TEXT NOT NULL DEFAULT ''", "kind TEXT NOT NULL DEFAULT 'rss'"):
                try:
                    conn.execute(f"ALTER TABLE news_sources ADD COLUMN {col_def}")
                except sqlite3.OperationalError:
                    pass
            if SOURCES_SEED_FILE.exists():
                seed = json.loads(SOURCES_SEED_FILE.read_text(encoding="utf-8"))
                valid_ids = [s["source_id"] for s in seed]
                placeholders = ",".join("?" for _ in valid_ids)
                conn.execute(f"DELETE FROM news_sources WHERE source_id NOT IN ({placeholders})", valid_ids)
                for s in seed:
                    conn.execute(
                        """
                        INSERT OR REPLACE INTO news_sources (
                            source_id, name, url, feed_url, kind, region, trust_tier, enabled
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            s["source_id"],
                            s["name"],
                            s["url"],
                            s.get("feed_url", s["url"]),
                            s.get("kind", "rss"),
                            s["region"],
                            s["trust_tier"],
                            int(s.get("enabled", True)),
                        ),
                    )
            conn.commit()
        finally:
            conn.close()

    def list_sources(self, only_enabled: bool = True) -> list[dict]:
        conn = self._connect()
        try:
            q = "SELECT source_id, name, url, feed_url, kind, region, trust_tier, enabled FROM news_sources"
            if only_enabled:
                q += " WHERE enabled = 1"
            rows = conn.execute(q).fetchall()
            return [
                {
                    "source_id": r[0],
                    "name": r[1],
                    "url": r[2],
                    "feed_url": r[3] or r[2],
                    "kind": r[4] or "rss",
                    "region": r[5],
                    "trust_tier": r[6],
                    "enabled": bool(r[7]),
                }
                for r in rows
            ]
        finally:
            conn.close()

    def get_prefs(self, user_id: str) -> UserNewsPrefs:
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT prefs_json FROM user_news_prefs WHERE user_id = ?",
                (str(user_id),),
            ).fetchone()
            if not row:
                return UserNewsPrefs(user_id=str(user_id))
            data = json.loads(row[0])
            return UserNewsPrefs(
                user_id=str(user_id),
                countries=list(data.get("countries", [])),
                leagues=list(data.get("leagues", [])),
                clubs=list(data.get("clubs", [])),
                players=list(data.get("players", [])),
                custom=list(data.get("custom", [])),
            )
        finally:
            conn.close()

    def save_prefs(self, prefs: UserNewsPrefs) -> UserNewsPrefs:
        conn = self._connect()
        try:
            conn.execute(
                "INSERT OR REPLACE INTO user_news_prefs (user_id, prefs_json) VALUES (?, ?)",
                (str(prefs.user_id), json.dumps(prefs.to_dict(), ensure_ascii=False)),
            )
            conn.commit()
            return prefs
        finally:
            conn.close()

    def toggle_filter(self, user_id: str, category: str, value: str) -> UserNewsPrefs:
        prefs = self.get_prefs(user_id)
        if category not in ("countries", "leagues", "clubs", "players", "custom"):
            return prefs
        current: list[str] = getattr(prefs, category)
        if value in current:
            current.remove(value)
        else:
            current.append(value)
        return self.save_prefs(prefs)

    def add_custom_tag(self, user_id: str, tag: str) -> UserNewsPrefs:
        cleaned = tag.strip()[:40]
        prefs = self.get_prefs(user_id)
        if cleaned and cleaned not in prefs.custom:
            prefs.custom.append(cleaned)
            return self.save_prefs(prefs)
        return prefs

    def reset_prefs(self, user_id: str) -> UserNewsPrefs:
        return self.save_prefs(UserNewsPrefs(user_id=str(user_id)))

    def _fetch_trusted_feeds(
        self,
        custom_tags: list[str] | None = None,
        refresh: bool = False,
    ) -> list[dict]:
        if not self.live_enabled:
            return []
        tag_key = ",".join(sorted(t.lower() for t in (custom_tags or [])))
        cache_key = f"trusted_news_pool:{tag_key}"
        if not refresh:
            cached = self.cache.get(cache_key)
            if cached is not None:
                return cached

        trusted_sources = self.list_sources(only_enabled=True)
        collected: list[dict] = []
        seen_titles: set[str] = set()
        with httpx.Client(timeout=4.5, follow_redirects=True) as client:
            for tag in (custom_tags or [])[:3]:
                lat = transliterate_to_latin(tag)
                q_terms = f'"{tag}" OR "{lat}"' if lat != tag.lower() else f'"{tag}"'
                domains = "(site:ua.tribuna.com OR site:sport.ua OR site:bbc.com/sport OR site:espn.com OR site:theguardian.com OR site:skysports.com)"
                params = httpx.QueryParams({"q": f"{q_terms} {domains}", "hl": "uk", "gl": "UA", "ceid": "UA:uk"})
                try:
                    r = client.get(
                        f"https://news.google.com/rss/search?{params}",
                        headers={"User-Agent": "Mozilla/5.0 PocketFootballCoachBot/1.0"},
                    )
                    if r.status_code == 200:
                        for item in parse_rss_xml(r.text, "Перевірені джерела", limit=6):
                            key = item["title"].lower()[:70]
                            if key not in seen_titles:
                                seen_titles.add(key)
                                item["trust_tier"] = "Tier 1 (Пошук за тегом)"
                                collected.append(item)
                except Exception:
                    continue

            for src in trusted_sources:
                try:
                    resp = client.get(
                        src["feed_url"],
                        headers={"User-Agent": "Mozilla/5.0 PocketFootballCoachBot/1.0"},
                    )
                    if resp.status_code != 200:
                        continue
                    if src["kind"] == "html":
                        parsed = parse_html_headlines(resp.text, src["url"], src["name"], limit=12)
                    else:
                        parsed = parse_rss_xml(resp.text, src["name"], limit=15)
                    for item in parsed:
                        key = item["title"].lower()[:70]
                        if key not in seen_titles:
                            seen_titles.add(key)
                            item["trust_tier"] = src["trust_tier"]
                            collected.append(item)
                except Exception:
                    continue
        if collected:
            self.cache.set(cache_key, collected)
        return collected

    def _expand_keywords(self, prefs: UserNewsPrefs) -> list[tuple[str, list[str]]]:
        pairs: list[tuple[str, list[str]]] = []
        for cat in ("countries", "leagues", "clubs", "players"):
            cat_map = FILTER_CATALOG.get(cat, {})
            for label in getattr(prefs, cat):
                pairs.append((label, cat_map.get(label, [label.lower()])))
        for custom_tag in prefs.custom:
            low = custom_tag.lower()
            lat = transliterate_to_latin(low)
            stem = low[:-1] if len(low) > 5 else low
            variants = list(dict.fromkeys([low, stem, lat]))
            pairs.append((custom_tag, variants))
        return pairs

    def _ai_translate_and_curate(self, items: list[dict], selected_tags: list[str]) -> tuple[list[dict], str]:
        if not items:
            return items, ""
        translated = [dict(it) for it in items]
        if (
            self.settings
            and self.settings.llm_provider in ("gemini", "openai_compat")
            and self.settings.llm_api_key
        ):
            try:
                from openai import OpenAI

                client = OpenAI(
                    base_url=self.settings.llm_base_url,
                    api_key=self.settings.llm_api_key,
                    max_retries=0,
                )
                payload_in = [
                    {"index": idx, "source": it["source"], "title": it["title"], "summary": it.get("summary", "")}
                    for idx, it in enumerate(translated)
                ]
                focus = ", ".join(selected_tags) if selected_tags else "головні світові та українські новини"
                resp = client.chat.completions.create(
                    model=self.settings.llm_model,
                    messages=[
                        {
                            "role": "system",
                            "content": (
                                "Ти професійний український футбольний редактор. "
                                "Переклади КОЖЕН заголовок (title_uk) і короткий опис (summary_uk) виключно українською мовою. "
                                "Також напиши завершений короткий дайджест (digest, 2 речення українською) без обривів. "
                                "Поверни строго JSON: {\"digest\": \"...\", \"items\": [{\"index\": 0, \"title_uk\": \"...\", \"summary_uk\": \"...\"}]}"
                            ),
                        },
                        {
                            "role": "user",
                            "content": f"Фільтри користувача: {focus}\nНовини:\n{json.dumps(payload_in, ensure_ascii=False)}",
                        },
                    ],
                    response_format={"type": "json_object"},
                    temperature=0.2,
                    max_tokens=2048,
                    timeout=12.0,
                )
                raw = (resp.choices[0].message.content or "").strip()
                parsed = json.loads(raw)
                by_idx = {int(x["index"]): x for x in parsed.get("items", []) if "index" in x}
                for idx, it in enumerate(translated):
                    tr = by_idx.get(idx)
                    if tr:
                        if tr.get("title_uk"):
                            it["title"] = str(tr["title_uk"]).strip()
                        if tr.get("summary_uk"):
                            it["summary"] = str(tr["summary_uk"]).strip()
                digest = str(parsed.get("digest", "")).strip()
                if digest:
                    return translated, digest
            except Exception:
                pass
        unique_sources = list(dict.fromkeys(it["source"] for it in translated[:6]))
        focus_txt = f"за фільтром ({', '.join(selected_tags)})" if selected_tags else "з головних футбольних подій"
        return translated, f"ШІ відібрав {len(translated)} новин {focus_txt} із перевірених джерел: {', '.join(unique_sources)}."

    def get_news(
        self,
        user_id: str,
        limit: int = 6,
        offset: int = 0,
        refresh: bool = False,
    ) -> dict:
        prefs = self.get_prefs(user_id)
        selected = prefs.all_selected_labels()
        raw_items = self._fetch_trusted_feeds(custom_tags=prefs.custom, refresh=refresh)
        used_fallback = False
        if not raw_items:
            raw_items = list(FALLBACK_NEWS)
            used_fallback = True

        if not selected:
            total = len(raw_items)
            start = offset % total if total else 0
            page = (raw_items[start:] + raw_items[:start])[:limit] if total else []
            page_uk, digest = self._ai_translate_and_curate(page, selected)
            return {
                "items": page_uk,
                "matched_count": total,
                "filters": prefs.to_dict(),
                "fallback": used_fallback,
                "sources_count": len(self.list_sources(only_enabled=True)),
                "ai_digest": digest,
            }

        kw_pairs = self._expand_keywords(prefs)
        matched: list[dict] = []
        for item in raw_items:
            haystack = f"{item['title']} {item['summary']}".lower()
            tags_hit = [
                label
                for label, needles in kw_pairs
                if any(n in haystack for n in needles)
            ]
            if tags_hit:
                enriched = dict(item)
                enriched["matched_tags"] = tags_hit
                matched.append(enriched)

        if not matched and not used_fallback:
            for item in FALLBACK_NEWS:
                haystack = f"{item['title']} {item['summary']}".lower()
                tags_hit = [
                    label
                    for label, needles in kw_pairs
                    if any(n in haystack for n in needles)
                ]
                if tags_hit:
                    enriched = dict(item)
                    enriched["matched_tags"] = tags_hit
                    matched.append(enriched)

        matched.sort(key=lambda x: len(x.get("matched_tags", [])), reverse=True)
        total = len(matched)
        start = offset % total if total else 0
        page = (matched[start:] + matched[:start])[:limit] if total else []
        page_uk, digest = self._ai_translate_and_curate(page, selected)
        return {
            "items": page_uk,
            "matched_count": total,
            "filters": prefs.to_dict(),
            "fallback": used_fallback,
            "sources_count": len(self.list_sources(only_enabled=True)),
            "ai_digest": digest,
        }
