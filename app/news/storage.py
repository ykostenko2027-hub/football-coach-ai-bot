from dataclasses import dataclass, field
import json
from pathlib import Path
import sqlite3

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

SOURCES_SEED_FILE = Path(__file__).resolve().parent.parent / "news_sources.json"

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


class NewsStorage:
    def __init__(self, db_path: str = "data/coach.db", sources_seed: Path = SOURCES_SEED_FILE) -> None:
        self.db_path = db_path
        self.sources_seed = sources_seed
        self._mem_conn: sqlite3.Connection | None = None
        if db_path == ":memory:":
            self._mem_conn = sqlite3.connect(":memory:", check_same_thread=False)
        else:
            parent = Path(db_path).parent
            if parent:
                parent.mkdir(parents=True, exist_ok=True)
        self._init_tables()

    def _connect(self) -> tuple[sqlite3.Connection, bool]:
        if self._mem_conn is not None:
            return self._mem_conn, False
        return sqlite3.connect(self.db_path, check_same_thread=False), True

    def _init_tables(self) -> None:
        conn, close_conn = self._connect()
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
            if self.sources_seed.exists():
                seed = json.loads(self.sources_seed.read_text(encoding="utf-8"))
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
            if close_conn:
                conn.close()

    def list_sources(self, only_enabled: bool = True) -> list[dict]:
        conn, close_conn = self._connect()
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
            if close_conn:
                conn.close()

    def get_prefs(self, user_id: str) -> UserNewsPrefs:
        conn, close_conn = self._connect()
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
            if close_conn:
                conn.close()

    def save_prefs(self, prefs: UserNewsPrefs) -> UserNewsPrefs:
        conn, close_conn = self._connect()
        try:
            conn.execute(
                "INSERT OR REPLACE INTO user_news_prefs (user_id, prefs_json) VALUES (?, ?)",
                (str(prefs.user_id), json.dumps(prefs.to_dict(), ensure_ascii=False)),
            )
            conn.commit()
            return prefs
        finally:
            if close_conn:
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
