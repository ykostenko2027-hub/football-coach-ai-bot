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


def extract_minutes(text: str) -> int | None:
    t = text.lower()
    for pattern in TOTAL_MINUTES_PATTERNS:
        vals = [int(m.group(1)) for m in pattern.finditer(t) if int(m.group(1)) > 0]
        if vals:
            return vals[-1]
    vals = [int(m.group(1)) for m in NUMBER_BEFORE_UNIT_RE.finditer(t) if int(m.group(1)) > 0]
    if vals:
        return max(vals)
    vals = [int(m.group(1)) for m in UNIT_BEFORE_NUMBER_RE.finditer(t) if int(m.group(1)) > 0]
    if vals:
        return max(vals)
    return None


def clamp_workout_minutes(minutes: int) -> int:
    return max(MIN_WORKOUT_MINUTES, min(minutes, MAX_WORKOUT_MINUTES))
