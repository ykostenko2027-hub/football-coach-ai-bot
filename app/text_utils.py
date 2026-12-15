import re

MIN_WORKOUT_MINUTES = 5
MAX_WORKOUT_MINUTES = 90

MINUTE_UNIT_RE = r"(?:хвилин\w*|хв\.?|минут\w*|мин\.?|minutes?|mins?\.?)(?!\w)"
TOTAL_MARKER_RE = r"(?:всього|усього|загалом|загальний\s+час|итого|всего|на\s+все(?:\s+тренування)?|total)"
TOTAL_BRIDGE_RE = r"(?:[:—–-]\s*|(?:маю|є|есть|буде|будет|це|это|ще|еще|ещё|близько|приблизно|около|рівно|ровно|десь)\s+){0,2}"

TOTAL_MINUTES_PATTERNS = (
    re.compile(
        rf"(?<!\w){TOTAL_MARKER_RE}(?!\w)\s*{TOTAL_BRIDGE_RE}(?<![\d.,])(\d{{1,4}})(?:[.,]\d+)?(?!\d)\s*{MINUTE_UNIT_RE}",
        re.IGNORECASE,
    ),
    re.compile(
        rf"(?<!\w){TOTAL_MARKER_RE}(?!\w)\s*{TOTAL_BRIDGE_RE}(?<!\w){MINUTE_UNIT_RE}\s*(?<![\d.,])(\d{{1,4}})(?:[.,]\d+)?(?!\d)",
        re.IGNORECASE,
    ),
)

NUMBER_BEFORE_UNIT_RE = re.compile(
    rf"(?<![\d.,])(\d{{1,4}})(?:[.,]\d+)?(?!\d)\s*{MINUTE_UNIT_RE}",
    re.IGNORECASE,
)
UNIT_BEFORE_NUMBER_RE = re.compile(
    rf"(?<!\w){MINUTE_UNIT_RE}\s*(?<![\d.,])(\d{{1,4}})(?:[.,]\d+)?(?!\d)",
    re.IGNORECASE,
)

# Additive workout segments like "5 хвилин на розминку і 15 на удари"
# or "5 хв розминка, 15 удари і 5 заминка"
NON_MINUTE_FOLLOW_RE = (
    r"(?:сек\w*|секунд\w*|м(?![\w'])|метр\w*|кг|раз\w*|повтор\w*|сері\w*|подход\w*|"
    r"підход\w*|пляш\w*|бутылк\w*|фішк\w*|фишк\w*|конус\w*|крок\w*|шаг\w*|х\d|x\d)"
)
LABEL_WORD_RE = r"(?!(?:і|та|й|и|плюс|а|потім|потом)(?!\w))[а-яіїєґa-z'ʼ-]+"
ADDITIVE_START_RE = re.compile(
    rf"(?<![\d.,])(\d{{1,3}})(?!\d)\s*{MINUTE_UNIT_RE}"
    rf"(?:\s+{LABEL_WORD_RE}){{1,4}}",
    re.IGNORECASE,
)
ADDITIVE_CONT_RE = re.compile(
    rf"^\s*(?:,\s*(?:і|та|й|и)?\s*|(?:і|та|й|и|плюс|\+|а\s+потім|потім|потом)\s*)"
    rf"(?<![\d.,])(\d{{1,3}})(?!\d)"
    rf"(?:\s*{MINUTE_UNIT_RE})?"
    rf"(?!\s*{NON_MINUTE_FOLLOW_RE})"
    rf"(?:\s+{LABEL_WORD_RE}){{0,4}}",
    re.IGNORECASE,
)
PAST_OR_SUBSET_RE = re.compile(
    r"(?<!\w)(?:була|був|було|была|был|было|вже|уже|з\s+них|із\s+них|из\s+них)(?!\w)",
    re.IGNORECASE,
)

VERBAL_DURATION_PATTERNS: tuple[tuple[re.Pattern[str], int], ...] = (
    (re.compile(r"(?<!\w)(?:півтори\s+годин\w*|полтора\s+часа)(?!\w)", re.IGNORECASE), 90),
    (re.compile(r"(?<!\w)(?:пів\s*годин\w*|пол\s*часа)(?!\w)", re.IGNORECASE), 30),
    (re.compile(r"(?<!\w)(?:чверть\s+годин\w*|четверть\s+часа)(?!\w)", re.IGNORECASE), 15),
)
NUMERIC_HOURS_RE = re.compile(
    r"(?<![\d.,])(\d{1,2})(?!\d)\s*(?:годин\w*|час(?:а|ов)?)(?!\w)",
    re.IGNORECASE,
)
SINGLE_HOUR_RE = re.compile(
    r"(?<!\w)(?:годину|година|годинку|один\s+час)(?!\w)",
    re.IGNORECASE,
)


def _extract_additive_minutes(text: str) -> int | None:
    if PAST_OR_SUBSET_RE.search(text):
        return None
    for m in ADDITIVE_START_RE.finditer(text):
        first = int(m.group(1))
        if first <= 0:
            continue
        parts = [first]
        pos = m.end()
        while True:
            cont = ADDITIVE_CONT_RE.match(text[pos:])
            if not cont:
                break
            val = int(cont.group(1))
            if val <= 0:
                break
            parts.append(val)
            pos += cont.end()
        if len(parts) >= 2:
            return sum(parts)
    return None


def _extract_verbal_minutes(text: str) -> int | None:
    for pattern, mins in VERBAL_DURATION_PATTERNS:
        if pattern.search(text):
            return mins
    m_hr = NUMERIC_HOURS_RE.search(text)
    if m_hr:
        hrs = int(m_hr.group(1))
        if hrs > 0:
            return hrs * 60
    if SINGLE_HOUR_RE.search(text):
        return 60
    return None


def extract_minutes(text: str) -> int | None:
    t = text.lower()
    for pattern in TOTAL_MINUTES_PATTERNS:
        vals = [int(m.group(1)) for m in pattern.finditer(t) if int(m.group(1)) > 0]
        if vals:
            return vals[-1]

    additive = _extract_additive_minutes(t)
    if additive is not None:
        return additive

    vals = [int(m.group(1)) for m in NUMBER_BEFORE_UNIT_RE.finditer(t) if int(m.group(1)) > 0]
    if vals:
        return max(vals)
    vals = [int(m.group(1)) for m in UNIT_BEFORE_NUMBER_RE.finditer(t) if int(m.group(1)) > 0]
    if vals:
        return max(vals)

    return _extract_verbal_minutes(t)


def clamp_workout_minutes(minutes: int) -> int:
    return max(MIN_WORKOUT_MINUTES, min(minutes, MAX_WORKOUT_MINUTES))
