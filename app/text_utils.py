import re

MIN_WORKOUT_MINUTES = 5
MAX_WORKOUT_MINUTES = 90

MINUTE_UNIT_RE = r"(?:хвилин(?:а|у|и|ок|ку)?|хв\.?|минут(?:а|у|ы|ок|ку)?|мин\.?|minutes?|mins?\.?)(?!\w)"
HOUR_UNIT_RE = r"(?:годин\w*|год\.?|час(?:а|ов)?|hours?|hrs?\.?)(?!\w)"
TOTAL_MARKER_RE = r"(?:всього|усього|загалом|загальний\s+час|итого|всего|на\s+все(?:\s+тренування)?|total)"
TOTAL_BRIDGE_RE = r"(?:[:—–-]\s*|(?:маю|є|есть|буде|будет|це|это|ще|еще|ещё|близько|приблизно|около|рівно|ровно|десь)\s+){0,2}"

TOTAL_CLAUSE_RE = re.compile(
    rf"(?<!\w){TOTAL_MARKER_RE}(?!\w)\s*{TOTAL_BRIDGE_RE}([^,;.\n]+)",
    re.IGNORECASE,
)

# Subset marker like "20 хвилин на тренування, з них 5 хв розминка" -> parse part before "з них".
SUBSET_SPLIT_RE = re.compile(r"\b(?:з\s+них|із\s+них|из\s+них)\b", re.IGNORECASE)

# Contrast between past workout and current available time:
# "Вчора тренувався 60 хв, сьогодні маю 15 хв на дриблінг"
PAST_CONTRAST_RE = re.compile(
    r"(?<!\w)(?:вчора|вчера|минулого\s+разу|в\s+прошлый\s+раз|була|був|було|была|был|было)(?!\w)",
    re.IGNORECASE,
)
PRESENT_ANCHOR_RE = re.compile(
    r"(?<!\w)(?:сьогодні|сегодня|зараз|сейчас|тепер|теперь)(?!\w)",
    re.IGNORECASE,
)
PAST_ONLY_RE = re.compile(
    r"(?<!\w)(?:була|був|було|была|был|было|вже|уже)(?!\w)",
    re.IGNORECASE,
)

# Tokens representing explicit durations in text order.
DURATION_TOKEN_RE = re.compile(
    rf"(?P<half_plus>півтори\s+годин\w*|полтора\s+часа)(?!\w)"
    rf"|(?P<half>пів\s*годин\w*|пол\s*часа)(?!\w)"
    rf"|(?P<quarter>чверть\s+годин\w*|четверть\s+часа)(?!\w)"
    rf"|(?<![\d.,])(?P<num_hr>\d{{1,2}}(?:[.,]\d+)?)(?!\d)\s*{HOUR_UNIT_RE}"
    rf"|(?<!\w)(?P<one_hr>одну\s+годину|один\s+час|годину|година|годинку)(?!\w)"
    rf"|(?<![\d.,+])(?P<num_min>\d{{1,4}})(?:[.,]\d+)?(?!\d)\s*{MINUTE_UNIT_RE}"
    rf"|(?<!\w){MINUTE_UNIT_RE}\s*(?<![\d.,])(?P<unit_min>\d{{1,4}})(?:[.,]\d+)?(?!\d)",
    re.IGNORECASE,
)

# Non-minute counters that follow a bare number ("10 ударів", "30 передач", "15 м", "4 пляшки").
NON_MINUTE_FOLLOW_RE = re.compile(
    r"^\s*(?:"
    r"сек\w*|секунд\w*|м(?![\w'])|метр\w*|км(?![\w'])|кг(?![\w'])|"
    r"раз\w*|повтор\w*|сері\w*|сери\w*|подход\w*|підход\w*|"
    r"ударів|ударов|передач\w*|пасів|пасов|"
    r"присідан\w*|приседан\w*|віджиман\w*|отжиман\w*|стрибк\w*|прыжк\w*|спринт\w*|ривк\w*|рывк\w*|"
    r"пляш\w*|бутылк\w*|фішк\w*|фишк\w*|конус\w*|крок\w*|шаг\w*|м['ʼ]?яч\w*|мяч\w*|"
    r"гравц\w*|игрок\w*|люд\w*|осіб|х\d|x\d|"
    r"місяц\w*|месяц\w*|тижн\w*|недел\w*|дн\w*|рок\w*|лет|літ|годин\w*|час\w*"
    r")(?!\w)",
    re.IGNORECASE,
)

# Connector followed by a bare number (without explicit minute unit), e.g.:
# "і 15 на удари", ", потім 20 на паси", ", а 15 на дриблінг", ", 15 удари"
BARE_ADDITIVE_RE = re.compile(
    r"(?:,\s*(?:і|та|й|и|а\s+потім|потім|потом|а)?\s*|(?:^|\s)(?:і|та|й|и|плюс|\+|а\s+потім|потім|потом|а)\s+)"
    r"(?<![\d.,])(\d{1,3})(?!\d)",
    re.IGNORECASE,
)

JOIN_BETWEEN_HR_MIN_RE = re.compile(r"^\s*(?:і|та|й|и|\+|плюс)?\s*$", re.IGNORECASE)
ADDITIVE_CONNECTOR_RE = re.compile(
    r"(?:,|(?<!\w)(?:і|та|й|и|плюс|потім|потом|а)(?!\w)|\+)",
    re.IGNORECASE,
)


def _find_duration_tokens(text: str) -> list[tuple[int, int, int, str]]:
    """Return list of (start, end, minutes, kind) where kind is 'hour' or 'minute'."""
    tokens: list[tuple[int, int, int, str]] = []
    for m in DURATION_TOKEN_RE.finditer(text):
        if m.group("half_plus"):
            mins, kind = 90, "hour"
        elif m.group("half"):
            mins, kind = 30, "hour"
        elif m.group("quarter"):
            mins, kind = 15, "hour"
        elif m.group("num_hr"):
            val = float(m.group("num_hr").replace(",", "."))
            mins, kind = int(round(val * 60)), "hour"
        elif m.group("one_hr"):
            mins, kind = 60, "hour"
        elif m.group("num_min"):
            mins, kind = int(m.group("num_min")), "minute"
        elif m.group("unit_min"):
            mins, kind = int(m.group("unit_min")), "minute"
        else:
            continue
        if mins > 0:
            tokens.append((m.start(), m.end(), mins, kind))

    # Merge adjacent compound hour + minute expressions like "1 година 15 хвилин" or "годину і 20 хв".
    merged: list[tuple[int, int, int, str]] = []
    i = 0
    while i < len(tokens):
        s1, e1, m1, k1 = tokens[i]
        if (
            k1 == "hour"
            and i + 1 < len(tokens)
            and tokens[i + 1][3] == "minute"
            and JOIN_BETWEEN_HR_MIN_RE.match(text[e1 : tokens[i + 1][0]])
        ):
            s2, e2, m2, _ = tokens[i + 1]
            merged.append((s1, e2, m1 + m2, "compound"))
            i += 2
        else:
            merged.append((s1, e1, m1, k1))
            i += 1
    return merged


def _extract_bare_additives_in_span(span: str) -> list[int]:
    """Find bare-number workout durations after connectors inside text following an explicit duration."""
    extras: list[int] = []
    for m in BARE_ADDITIVE_RE.finditer(span):
        val = int(m.group(1))
        if val <= 0 or val > MAX_WORKOUT_MINUTES:
            continue
        tail = span[m.end() :]
        if NON_MINUTE_FOLLOW_RE.match(tail):
            continue
        # Must either be followed by "на <activity>" or a non-counting activity word (or end of clause).
        if re.match(r"^\s*на\s+\d", tail, re.IGNORECASE):
            continue
        extras.append(val)
    return extras


def _parse_segment_durations(text: str) -> int | None:
    tokens = _find_duration_tokens(text)
    if not tokens:
        return None

    has_past = bool(PAST_ONLY_RE.search(text))

    # Collect explicit tokens + any bare additive numbers appearing between/after them.
    if not has_past:
        parts: list[int] = []
        for idx, (s, e, mins, _kind) in enumerate(tokens):
            parts.append(mins)
            next_start = tokens[idx + 1][0] if idx + 1 < len(tokens) else len(text)
            gap = text[e:next_start]
            parts.extend(_extract_bare_additives_in_span(gap))

        if len(parts) >= 2:
            # Verify there is actually an additive structure (connector between parts).
            first_start = tokens[0][0]
            last_end = len(text) if len(parts) > len(tokens) else tokens[-1][1]
            if ADDITIVE_CONNECTOR_RE.search(text[first_start:last_end]):
                return sum(parts)

    return max(m for _, _, m, _ in tokens)


def extract_minutes(text: str) -> int | None:
    t = text.lower()

    # 1. Explicit total markers ("всього 30 хвилин", "загалом 1 година 15 хв", etc.)
    total_matches = list(TOTAL_CLAUSE_RE.finditer(t))
    if total_matches:
        for tm in reversed(total_matches):
            clause = SUBSET_SPLIT_RE.split(tm.group(1), maxsplit=1)[0]
            toks = _find_duration_tokens(clause)
            if toks:
                return toks[0][2]

    # 2. If user contrasts past session with today ("Вчора 60 хв, сьогодні маю 15 хв"),
    #    parse only the present clause.
    if PAST_CONTRAST_RE.search(t):
        present = PRESENT_ANCHOR_RE.search(t)
        if present:
            val = _parse_segment_durations(t[present.start() :])
            if val is not None:
                return val

    # 3. Strip subset explanations ("20 хвилин на тренування, з них 5 хв розминка")
    main_part = SUBSET_SPLIT_RE.split(t, maxsplit=1)[0]
    val = _parse_segment_durations(main_part)
    if val is not None:
        return val

    return _parse_segment_durations(t)


def clamp_workout_minutes(minutes: int) -> int:
    return max(MIN_WORKOUT_MINUTES, min(minutes, MAX_WORKOUT_MINUTES))


IFAB_LAW_RE = re.compile(
    r"(?<!\w)(?:правил(?:о|а|у|і|ом|ами|ах)?|law|laws|rule|rules)\s*(?:№\s*)?(\d{1,3})(?:\s*[-–—]\s*(\d{1,3}))?",
    re.IGNORECASE,
)


def extract_ifab_law_numbers(text: str) -> list[int]:
    found: list[int] = []
    for match in IFAB_LAW_RE.finditer(text):
        start = int(match.group(1))
        end = int(match.group(2)) if match.group(2) else start
        if end >= start and end - start <= 20:
            found.extend(range(start, end + 1))
        else:
            found.append(start)
            if match.group(2):
                found.append(end)
    return found
