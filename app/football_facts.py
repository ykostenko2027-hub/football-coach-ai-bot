from datetime import datetime, timezone
import re
import httpx
from app.cache import TTLCache

PLAYERS_DB = {
    "мбаппе": {
        "name": "Кіліан Мбаппе (Kylian Mbappé)",
        "Aliases": ["мбаппе", "mbappe", "кіліан", "килиан"],
        "height_cm": 178,
        "position": "Нападник",
        "club": "Реал Мадрид",
        "national_team": "Франція",
        "foot": "Права",
    },
    "голанд": {
        "name": "Ерлінг Голанд (Erling Haaland)",
        "Aliases": ["голанд", "холанд", "haaland", "ерлінг", "эрлинг"],
        "height_cm": 195,
        "position": "Центральний нападник",
        "club": "Манчестер Сіті",
        "national_team": "Норвегія",
        "foot": "Ліва",
    },
    "мессі": {
        "name": "Ліонель Мессі (Lionel Messi)",
        "Aliases": ["мессі", "месси", "messi", "ліонель", "лео мессі"],
        "height_cm": 170,
        "position": "Нападник / атакувальний півзахисник",
        "club": "Інтер Маямі",
        "national_team": "Аргентина",
        "foot": "Ліва",
    },
    "роналду": {
        "name": "Кріштіану Роналду (Cristiano Ronaldo)",
        "Aliases": ["роналду", "ronaldo", "кріштіану", "криштиану", "cr7"],
        "height_cm": 187,
        "position": "Нападник",
        "club": "Аль-Наср",
        "national_team": "Португалія",
        "foot": "Права (обидві)",
    },
    "беллінгем": {
        "name": "Джуд Беллінгем (Jude Bellingham)",
        "Aliases": ["беллінгем", "беллингем", "bellingham", "джуд"],
        "height_cm": 186,
        "position": "Атакувальний півзахисник",
        "club": "Реал Мадрид",
        "national_team": "Англія",
        "foot": "Права",
    },
    "вінісіус": {
        "name": "Вінісіус Жуніор (Vinícius Júnior)",
        "Aliases": ["вінісіус", "винисиус", "vinicius", "віні"],
        "height_cm": 176,
        "position": "Лівий вінгер",
        "club": "Реал Мадрид",
        "national_team": "Бразилія",
        "foot": "Права",
    },
    "ямаль": {
        "name": "Ламін Ямаль (Lamine Yamal)",
        "Aliases": ["ямаль", "ямал", "yamal", "ламін"],
        "height_cm": 180,
        "position": "Правий вінгер",
        "club": "Барселона",
        "national_team": "Іспанія",
        "foot": "Ліва",
    },
    "довбик": {
        "name": "Артем Довбик (Artem Dovbyk)",
        "Aliases": ["довбик", "dovbyk", "артем довбик"],
        "height_cm": 189,
        "position": "Центральний нападник",
        "club": "Рома",
        "national_team": "Україна",
        "foot": "Ліва",
    },
    "лунін": {
        "name": "Андрій Лунін (Andriy Lunin)",
        "Aliases": ["лунін", "лунин", "lunin", "андрій лунін"],
        "height_cm": 191,
        "position": "Воротар",
        "club": "Реал Мадрид",
        "national_team": "Україна",
        "foot": "Права",
    },
    "мудрик": {
        "name": "Михайло Мудрик (Mykhailo Mudryk)",
        "Aliases": ["мудрик", "mudryk", "михайло мудрик"],
        "height_cm": 175,
        "position": "Лівий вінгер",
        "club": "Челсі",
        "national_team": "Україна",
        "foot": "Права",
    },
    "зінченко": {
        "name": "Олександр Зінченко (Oleksandr Zinchenko)",
        "Aliases": ["зінченко", "зинченко", "zinchenko"],
        "height_cm": 175,
        "position": "Лівий захисник / півзахисник",
        "club": "Арсенал",
        "national_team": "Україна",
        "foot": "Ліва",
    },
    "забарний": {
        "name": "Ілля Забарний (Illia Zabarnyi)",
        "Aliases": ["забарний", "забарный", "zabarnyi"],
        "height_cm": 189,
        "position": "Центральний захисник",
        "club": "Борнмут",
        "national_team": "Україна",
        "foot": "Права",
    },
    "салах": {
        "name": "Мохамед Салах (Mohamed Salah)",
        "Aliases": ["салах", "salah", "мо салах"],
        "height_cm": 175,
        "position": "Правий вінгер",
        "club": "Ліверпуль",
        "national_team": "Єгипет",
        "foot": "Ліва",
    },
    "кейн": {
        "name": "Гаррі Кейн (Harry Kane)",
        "Aliases": ["кейн", "kane", "гаррі кейн", "харри кейн"],
        "height_cm": 188,
        "position": "Центральний нападник",
        "club": "Баварія",
        "national_team": "Англія",
        "foot": "Права",
    },
    "левандовський": {
        "name": "Роберт Левандовський (Robert Lewandowski)",
        "Aliases": ["левандовськ", "левандовск", "lewandowski"],
        "height_cm": 185,
        "position": "Центральний нападник",
        "club": "Барселона",
        "national_team": "Польща",
        "foot": "Права",
    },
}

TEAMS_DB = {
    "real_madrid": {
        "name": "Реал Мадрид (Real Madrid)",
        "aliases": ["реал мадрид", "реала", "реалу", "рела мадрид", "real madrid", "мадридськ"],
        "stadium": "Сантьяго Бернабеу (Estadio Santiago Bernabéu), Мадрид — 81 044 місця",
        "league": "Ла Ліга (Іспанія) / Ліга чемпіонів УЄФА",
        "espn_team_id": "86",
        "sportsdb_query": "Real_Madrid",
    },
    "barcelona": {
        "name": "Барселона (FC Barcelona)",
        "aliases": ["барселон", "барса", "барси", "barcelona"],
        "stadium": "Олімпійський стадіон Люїса Кумпаньша / оновлений Камп Ноу (Spotify Camp Nou), Барселона",
        "league": "Ла Ліга (Іспанія) / Ліга чемпіонів УЄФА",
        "espn_team_id": "83",
        "sportsdb_query": "Barcelona",
    },
    "man_city": {
        "name": "Манчестер Сіті (Manchester City)",
        "aliases": ["манчестер сіті", "манчестер сити", "ман сіті", "ман сити", "manchester city"],
        "stadium": "Етіхад Стедіум (Etihad Stadium), Манчестер — 53 400 місць",
        "league": "Англійська Прем'єр-ліга (АПЛ)",
        "espn_team_id": "382",
        "sportsdb_query": "Manchester_City",
    },
    "arsenal": {
        "name": "Арсенал (Arsenal FC)",
        "aliases": ["арсенал", "arsenal", "канонір"],
        "stadium": "Емірейтс Стедіум (Emirates Stadium), Лондон — 60 704 місця",
        "league": "Англійська Прем'єр-ліга (АПЛ)",
        "espn_team_id": "359",
        "sportsdb_query": "Arsenal",
    },
    "liverpool": {
        "name": "Ліверпуль (Liverpool FC)",
        "aliases": ["ліверпуль", "ливерпуль", "liverpool"],
        "stadium": "Енфілд (Anfield), Ліверпуль — 61 276 місць",
        "league": "Англійська Прем'єр-ліга (АПЛ)",
        "espn_team_id": "364",
        "sportsdb_query": "Liverpool",
    },
    "chelsea": {
        "name": "Челсі (Chelsea FC)",
        "aliases": ["челсі", "челси", "chelsea"],
        "stadium": "Стемфорд Бридж (Stamford Bridge), Лондон — 40 341 місце",
        "league": "Англійська Прем'єр-ліга (АПЛ)",
        "espn_team_id": "363",
        "sportsdb_query": "Chelsea",
    },
    "bayern": {
        "name": "Баварія Мюнхен (Bayern Munich)",
        "aliases": ["баварі", "бавари", "bayern"],
        "stadium": "Альянц Арена (Allianz Arena), Мюнхен — 75 024 місця",
        "league": "Бундесліга (Німеччина)",
        "espn_team_id": "132",
        "sportsdb_query": "Bayern_Munich",
    },
    "psg": {
        "name": "Парі Сен-Жермен (PSG)",
        "aliases": ["псж", "парі сен-жермен", "пари сен-жермен", "psg"],
        "stadium": "Парк де Пренс (Parc des Princes), Париж — 47 929 місць",
        "league": "Ліга 1 (Франція)",
        "espn_team_id": "160",
        "sportsdb_query": "Paris_SG",
    },
    "dynamo_kyiv": {
        "name": "Динамо Київ (Dynamo Kyiv)",
        "aliases": ["динамо київ", "динамо киев", "dynamo kyiv", "київське динамо"],
        "stadium": "Стадіон «Динамо» ім. Валерія Лобановського (16 873 місця) / НСК «Олімпійський», Київ",
        "league": "Українська Прем'єр-ліга (УПЛ)",
        "espn_team_id": "440",
        "sportsdb_query": "Dynamo_Kyiv",
    },
    "shakhtar": {
        "name": "Шахтар Донецьк (Shakhtar Donetsk)",
        "aliases": ["шахтар", "шахтер", "shakhtar"],
        "stadium": "Арена Львів (в УПЛ) / Фельтінс-Арена (єврокубки)",
        "league": "Українська Прем'єр-ліга (УПЛ)",
        "espn_team_id": "493",
        "sportsdb_query": "Shakhtar_Donetsk",
    },
    "england_nt": {
        "name": "Збірна Англії з футболу (England National Team)",
        "aliases": ["збірна англі", "збірної англі", "сборная англи", "сборной англи", "england national", "англії", "англии"],
        "stadium": "Вемблі (Wembley Stadium), Лондон — 90 000 місць (головний домашній стадіон збірної Англії)",
        "league": "УЄФА / Відбір ЧС та Ліга націй",
        "espn_team_id": "448",
        "sportsdb_query": "England",
    },
    "ukraine_nt": {
        "name": "Збірна України з футболу (Ukraine National Team)",
        "aliases": ["збірна україн", "збірної україн", "сборная украин", "сборной украин"],
        "stadium": "НСК «Олімпійський» (Київ, 70 050 місць); офіційні матчі тимчасово проводяться на стадіонах Польщі та Німеччини",
        "league": "УЄФА / Відбір ЧС та Ліга націй",
        "espn_team_id": "457",
        "sportsdb_query": "Ukraine",
    },
    "spain_nt": {
        "name": "Збірна Іспанії з футболу (Spain National Team)",
        "aliases": ["збірна іспані", "сборная испани", "збірної іспані"],
        "stadium": "Ротація домашніх арен Іспанії (Ла Картуха в Севільї, Сантьяго Бернабеу, Месталья)",
        "league": "УЄФА / Чинний чемпіон Європи",
        "espn_team_id": "164",
        "sportsdb_query": "Spain",
    },
    "france_nt": {
        "name": "Збірна Франції з футболу (France National Team)",
        "aliases": ["збірна франці", "сборная франци", "збірної франці"],
        "stadium": "Стад де Франс (Stade de France), Сен-Дені — 80 698 місць",
        "league": "УЄФА",
        "espn_team_id": "478",
        "sportsdb_query": "France",
    },
    "brazil_nt": {
        "name": "Збірна Бразилії з футболу (Brazil National Team)",
        "aliases": ["збірна бразилі", "сборная бразили", "збірної бразилі"],
        "stadium": "Маракана (Estádio do Maracanã), Ріо-де-Жанейро — 78 838 місць",
        "league": "КОНМЕБОЛ",
        "espn_team_id": "205",
        "sportsdb_query": "Brazil",
    },
    "argentina_nt": {
        "name": "Збірна Аргентини з футболу (Argentina National Team)",
        "aliases": ["збірна аргентин", "сборная аргентин", "збірної аргентин"],
        "stadium": "Монументаль (Estadio Más Monumental), Буенос-Айрес — 84 567 місць",
        "league": "КОНМЕБОЛ / Чинний чемпіон світу",
        "espn_team_id": "202",
        "sportsdb_query": "Argentina",
    },
}


class FootballFactsResolver:
    def __init__(self, live_enabled: bool = True, timeout_s: float = 2.5) -> None:
        self.live_enabled = live_enabled
        self.timeout_s = timeout_s
        self.cache = TTLCache(ttl_s=900)

    def _find_player(self, text_lower: str) -> dict | None:
        for p in PLAYERS_DB.values():
            if any(alias in text_lower for alias in p["Aliases"]):
                return p
        return None

    def _find_team(self, text_lower: str) -> dict | None:
        for t in TEAMS_DB.values():
            if any(alias in text_lower for alias in t["aliases"]):
                return t
        return None

    def _fetch_espn_next_match(self, espn_team_id: str) -> str | None:
        if not self.live_enabled or not espn_team_id:
            return None
        cache_key = f"espn_next:{espn_team_id}"
        cached = self.cache.get(cache_key)
        if cached is not None:
            return cached
        url = f"https://site.api.espn.com/apis/site/v2/sports/soccer/all/teams/{espn_team_id}/schedule?fixture=true"
        try:
            with httpx.Client(timeout=self.timeout_s) as client:
                r = client.get(url)
                if r.status_code != 200:
                    return None
                events = r.json().get("events") or []
                now_iso = datetime.now(timezone.utc).isoformat()
                upcoming = [ev for ev in events if ev.get("date", "") >= now_iso[:10]]
                target = upcoming[0] if upcoming else (events[0] if events else None)
                if not target:
                    return None
                name = target.get("name", "")
                raw_date = target.get("date", "")
                league_name = (target.get("season") or {}).get("displayName", "")
                try:
                    dt = datetime.fromisoformat(raw_date.replace("Z", "+00:00"))
                    date_str = dt.strftime("%d.%m.%Y о %H:%M UTC")
                except Exception:
                    date_str = raw_date
                summary = f"Найближчий матч за розкладом: {name} ({date_str}). {league_name}".strip()
                self.cache.set(cache_key, summary)
                return summary
        except Exception:
            return None

    def _fetch_sportsdb_player(self, query: str) -> str | None:
        if not self.live_enabled:
            return None
        cache_key = f"sdb_p:{query}"
        cached = self.cache.get(cache_key)
        if cached is not None:
            return cached
        try:
            with httpx.Client(timeout=self.timeout_s) as client:
                r = client.get(
                    "https://www.thesportsdb.com/api/v1/json/3/searchplayers.php",
                    params={"p": query},
                )
                if r.status_code != 200:
                    return None
                players = r.json().get("player") or []
                soccer = [p for p in players if p.get("strSport") == "Soccer"]
                if not soccer:
                    return None
                p = soccer[0]
                info = (
                    f"{p.get('strPlayer')}: клуб — {p.get('strTeam')}, "
                    f"національність — {p.get('strNationality')}, "
                    f"позиція — {p.get('strPosition')}, "
                    f"зріст — {p.get('strHeight') or 'н/д'}, "
                    f"дата народження — {p.get('dateBorn') or 'н/д'}."
                )
                self.cache.set(cache_key, info)
                return info
        except Exception:
            return None

    def resolve(self, user_text: str) -> list[str]:
        t = user_text.lower()
        facts: list[str] = []

        player = self._find_player(t)
        if player:
            facts.append(
                f"Профіль гравця: {player['name']} — зріст {player['height_cm']} см, "
                f"позиція: {player['position']}, клуб: {player['club']}, "
                f"збірна: {player['national_team']}, робоча нога: {player['foot']}."
            )

        team = self._find_team(t)
        if team:
            facts.append(
                f"Команда: {team['name']} | Домашній стадіон: {team['stadium']} | Турнір: {team['league']}."
            )
            wants_match = any(
                w in t
                for w in (
                    "матч",
                    "коли грає",
                    "когда",
                    "следующ",
                    "наступн",
                    "розклад",
                    "расписан",
                    "проти кого",
                )
            )
            if wants_match:
                live_match = self._fetch_espn_next_match(team.get("espn_team_id", ""))
                if live_match:
                    facts.append(f"Актуальний розклад ({team['name']}): {live_match}")
                else:
                    facts.append(
                        f"Розклад ({team['name']}): команда виступає у турнірі {team['league']}; домашні ігри приймає на арені {team['stadium']}."
                    )

        if not player and any(w in t for w in ("зріст", "рост", "скільки см", "height")):
            latin = re.findall(r"[A-Za-z]{4,}", user_text)
            if latin:
                live_p = self._fetch_sportsdb_player(" ".join(latin[:2]))
                if live_p:
                    facts.append(live_p)

        return facts
