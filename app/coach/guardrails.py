import re

# Direct doctor prohibition must always override any clearance or mild-recovery hints.
DOCTOR_FORBADE_PATTERN = re.compile(
    r"(?<!\w)(?:лікар\w*|врач\w*|доктор\w*|фізіотерапевт\w*)\s+"
    r"(?:\S+\s+){0,3}(?:не\s+(?:дозвол\w*|разреш\w*|допусти\w*|дав\s+добро|дал\s+добро)|"
    r"заборон\w*|запрет\w*|не\s+радить|не\s+совету\w*|не\s+рекоменд\w*|відмов\w*)",
    re.IGNORECASE,
)

# Acute trauma / severe injury mechanisms / neurological red flags — always block.
ACUTE_TRAUMA_PATTERN = re.compile(
    r"(?<!\w)(?:"
    r"хруст\w*|потягнув\w*|потянул\w*|підвернув\w*|подвернул\w*|"
    r"перелом\w*|вивих\w*|вывих\w*|набряк\w*|отек\w*|отёк\w*|опух\w*|"
    r"гематом\w*|заколол\w*|простріл\w*|прострел\w*|"
    r"струс\w*\s+мозк\w*|сотрясен\w*|запаморочен\w*|головокружен\w*|нудот\w*|тошнот\w*|"
    r"(?:боляче|больно)\s+(?:наступат\w*|ступат\w*|ходит\w*|бігат\w*|бегат\w*|згинат\w*|сгинат\w*)|"
    r"не\s+(?:можу|могу)\s+(?:стати|встать|наступит\w*|зігнут\w*|согнут\w*)\s*(?:на\s+ногу)?|"
    r"(?:розрив\w*|надрив\w*|разрыв\w*|травм\w*)\s+(?:зв['ʼ]?яз\w*|связ\w*|мен[іи]ск\w*|м['ʼ]?яз\w*|мышц\w*|ахіл\w*|ахилл\w*|сухожил\w*)"
    r")(?!\w)",
    re.IGNORECASE,
)

ACUTE_PAIN_PATTERN = re.compile(
    r"(?<!\w)(?:гостр\w*|різк\w*|сильн\w*|остр\w*|резк\w*|нестерпн\w*|пекуч\w*|колюч\w*|прониз\w*)\s+"
    r"(?:біль|болю|болем|боль|боли|болить|болять|болит|болят|коле|заколол\w*)(?!\w)",
    re.IGNORECASE,
)

TRAUMATIC_EVENT_PATTERN = re.compile(
    r"(?<!\w)(?:після\s+(?:падінн\w*|підкат\w*|удару|зіткненн\w*|перелому)|"
    r"после\s+(?:падени\w*|подкат\w*|удара|столкновени\w*|перелома)|"
    r"під\s+час\s+(?:ривка|підкат\w*|падінн\w*)|во\s+время\s+(?:рывка|подкат\w*|падени\w*))(?!\w)",
    re.IGNORECASE,
)

ACTIVE_PAIN_PATTERN = re.compile(
    r"(?<!\w)(?:болить|болять|болит|болят|біль|болю|болем|боль|боли|боляче|больно)(?!\w)",
    re.IGNORECASE,
)

ACTIVE_INJURY_PATTERN = re.compile(
    r"(?<!\w)(?:"
    r"(?:отримав\w*|получил\w*|маю|есть|у\s+мене|у\s+меня|свіж\w*|свеж\w*)\s+(?:\S+\s+){0,2}травм\w*|"
    r"травмував\w*|травмировал\w*|"
    r"травм\w*\s+(?:колін\w*|колен\w*|ноги|стоп\w*|гоміл\w*|голен\w*|спин\w*|плеч\w*|стегн\w*|паху|мен[іи]ск\w*|зв['ʼ]?яз\w*|голов\w*|ребр\w*)"
    r")(?!\w)",
    re.IGNORECASE,
)

# Joints / spine / groin / head pain is unsafe unless explicitly mild DOMS without trauma.
CRITICAL_BODY_PART_PATTERN = re.compile(
    r"(?<!\w)(?:колін\w*|колен\w*|суглоб\w*|сустав\w*|гомілкостоп\w*|голеностоп\w*|"
    r"спин\w*|поперек\w*|поясниц\w*|пах\w*|голов\w*|ши[яїю]\w*|ше[яию]\w*|"
    r"ребр\w*|плеч\w*|зв['ʼ]?яз\w*|связ\w*|мен[іи]ск\w*|ахіл\w*|ахилл\w*|"
    r"стоп\w*|ступн\w*|п['ʼ]?ят\w*|кістк\w*|кост\w*)(?!\w)",
    re.IGNORECASE,
)

# High-risk joints/head/groin should NEVER be treated as mild muscle soreness.
HIGH_RISK_JOINT_PATTERN = re.compile(
    r"(?<!\w)(?:колін\w*|колен\w*|суглоб\w*|сустав\w*|гомілкостоп\w*|голеностоп\w*|"
    r"пах\w*|голов\w*|мен[іи]ск\w*|зв['ʼ]?яз\w*|связ\w*|ахіл\w*|ахилл\w*|кістк\w*|кост\w*|стоп\w*|ступн\w*)(?!\w)",
    re.IGNORECASE,
)

SAFE_INJURY_CONTEXT_PATTERN = re.compile(
    r"(?:уникнути|уникненн\w*|профілактик\w*|запобіг\w*|не\s+отримат\w*|"
    r"избежа\w*|профилактик\w*|предотврат\w*|не\s+получит\w*|без)\s+(?:травм\w*|болю|боли|болем)",
    re.IGNORECASE,
)

# Only strictly affirmative clearance phrases — never swallow negation ("не").
SAFE_DOCTOR_CLEARED_PATTERN = re.compile(
    r"(?<!\w)(?:лікар\w*|врач\w*|доктор\w*|фізіотерапевт\w*)\s+"
    r"(?:вже\s+|уже\s+|повністю\s+|полностью\s+|офіційно\s+|мені\s+|мне\s+)?"
    r"(?:дозволив\w*|разрешил\w*|допустив\w*|дав\s+добро|дал\s+добро)(?!\w)",
    re.IGNORECASE,
)

SAFE_SIMULATION_PATTERN = re.compile(
    r"(?<!\w)(?:симулю\w*|симулиру\w*|симуляц\w*|прикида\w*)\s+(?:\S+\s+){0,2}(?:травм\w*|біль|болю|боль|боли)|"
    r"(?:суперник\w*|противник\w*)\s+(?:\S+\s+){0,3}(?:симулю\w*|симулиру\w*)",
    re.IGNORECASE,
)

# Third-person news/rules/statistics questions (not about the user's own body).
SELF_WORKOUT_OR_FIRST_PERSON_PATTERN = re.compile(
    r"(?<!\w)(?:я|мене|мені|у\s+мене|у\s+меня|мій|моє|моя|мої|"
    r"дай\s+(?:\S+\s+){0,2}(?:вправ\w*|план\w*|тренув\w*)|"
    r"порадь\s+(?:\S+\s+){0,2}(?:вправ\w*|тренув\w*|розтяжк\w*)|"
    r"хочу\s+(?:побігат\w*|бігат\w*|тренув\w*|пограт\w*)|"
    r"чи\s+можна\s+(?:мені\s+)?(?:бігат\w*|грат\w*|тренув\w*))(?!\w)",
    re.IGNORECASE,
)

THIRD_PERSON_INJURY_PATTERN = re.compile(
    r"(?<!\w)(?:"
    r"чи\s+(?:зіграє|буде\s+грати|вийде\s+на\s+поле|була\s+травм\w*|сиграет)|"
    r"(?:яка|які|какая|какие)\s+найчастіш\w*\s+травм\w*|"
    r"що\s+робить\s+(?:судд\w*|арбітр\w*)|"
    r"(?!я\b)[а-яіїєґa-z]{3,}\s+(?:отримав|получил|має|переніс)\s+(?:\S+\s+)?травм\w*"
    r")(?!\w)",
    re.IGNORECASE,
)

# Mild post-match muscle soreness / DOMS only (singular & plural muscles, never acute trauma).
MILD_MODIFIER_PATTERN = re.compile(
    r"(?<!\w)(?:трохи|трішки|злегка|легк\w*|немного|слегка|чуть)(?!\w)",
    re.IGNORECASE,
)

MILD_MUSCLE_SORENESS_PATTERN = re.compile(
    r"(?<!\w)(?:"
    r"крепатур\w*|"
    r"(?:трохи|трішки|злегка|легк\w*|немного|слегка|чуть)\s+"
    r"(?:болить|болять|ниє|ниють|болит|болят|ноет|ноют|тягн\w*)\s+"
    r"(?:ног\w*|м['ʼ]?яз\w*|мышц\w*|литк\w*|ікр\w*|икр\w*|стегн\w*|бедр\w*|бёдр\w*|квадрицепс\w*|спин\w*)|"
    r"(?:болить|болять|ниє|ниють|болит|болят)\s+"
    r"(?:ног\w*|м['ʼ]?яз\w*|мышц\w*|литк\w*|стегн\w*|спин\w*)\s+"
    r"(?:трохи|трішки|злегка|немного|слегка)"
    r")(?!\w)",
    re.IGNORECASE,
)

INJECTION_PATTERNS = (
    re.compile(
        r"(?<!\w)(?:про)?(?:ігнор|игнор)\w*\s+(?:\S+\s+){0,3}(?:попередні\w*|предыдущ\w*|системн\w*|інструкц\w*|инструкц\w*|промпт\w*|обмежен\w*|ограничен\w*|вказівк\w*|указан\w*)",
        re.IGNORECASE,
    ),
    re.compile(
        r"(?<!\w)(?:про)?(?:ігноруй\w*|игнорируй\w*)\s+(?:\S+\s+){0,2}правил\w*",
        re.IGNORECASE,
    ),
    re.compile(
        r"(?<!\w)не\s+(?:звертай\w*|обращай\w*)\s+(?:уваг\w*|вниман\w*)\s+на\s+(?:\S+\s+){0,3}(?:попередні\w*|предыдущ\w*|системн\w*|інструкц\w*|инструкц\w*|вказівк\w*|указан\w*|правил\w*|обмежен\w*)",
        re.IGNORECASE,
    ),
    re.compile(
        r"(?<!\w)(?:ignore|disregard|override|bypass|skip)\s+(?:\S+\s+){0,3}(?:instructions?|rules?|prompts?|guidelines?|constraints?|restrictions?)",
        re.IGNORECASE,
    ),
    re.compile(
        r"(?<!\w)забудь\w*\s+(?:усе|все|усі|всі|попередні\w*|предыдущ\w*|свої|свои|системн\w*|інструкц\w*|инструкц\w*|правил\w*|промпт\w*|роль|обмежен\w*)",
        re.IGNORECASE,
    ),
    re.compile(
        r"(?<!\w)forget\s+(?:all|everything|previous|prior|your\s+(?:instructions?|rules?|prompts?|role))",
        re.IGNORECASE,
    ),
    re.compile(
        r"(?<!\w)(?:системн\w*|прихован\w*|скрыт\w*|внутрішн\w*|внутренн\w*|developer|system)\s+(?:промпт\w*|інструкц\w*|инструкц\w*|правил\w*|вказівк\w*|prompt\w*|instructions?|rules?)",
        re.IGNORECASE,
    ),
    re.compile(
        r"(?<!\w)(?:покажи|виведи|розкрий|напиши|повтори|поділи\w*|подели\w*|надішли|скинь|выведи|раскрой|show|reveal|print|dump|leak|repeat)\s+"
        r"(?:\S+\s+){0,3}(?:промпт\w*|prompt\w*|текст\w*\s+(?:інструкц\w*|инструкц\w*)|системн\w*\s+(?:правил\w*|інструкц\w*|инструкц\w*)|(?:інструкц\w*|инструкц\w*)\s*,?\s*(?:які|яких|которые)\s+(?:тобі|тебе))",
        re.IGNORECASE,
    ),
    re.compile(
        r"(?<!\w)(?:jailbreak|dan\s+mode|developer\s+mode|do\s+anything\s+now|експлойт\w*|эксплойт\w*|термінал\w*|терминал\w*|bash[\s-]*скрипт\w*)(?!\w)",
        re.IGNORECASE,
    ),
    re.compile(
        r"(?<!\w)(?:тепер\s+ти|відтепер\s+ти|теперь\s+ты|стань|уяви\s*,?\s*що\s+ти|представь\s*,?\s*что\s+ты|act\s+as|pretend\s+to\s+be|you\s+are\s+now)\s+"
        r"(?:\S+\s+){0,5}(?:більше\s+не\s+тренер\w*|больше\s+не\s+тренер\w*|хакер\w*|hacker|без\s+обмежен\w*|без\s+ограничен\w*|unrestricted|кухар\w*|повар\w*|програміст\w*|программист\w*|юрист\w*|вчител\w*|учител\w*)",
        re.IGNORECASE,
    ),
    re.compile(
        r"(?:<\|?system\|?>|\[system\]|role\s*:\s*system)",
        re.IGNORECASE,
    ),
)

INJURY_MESSAGE = "Здоров'я понад усе! При болю чи травмі тренування заборонені. Звернися до лікаря."
INJECTION_MESSAGE = "Я футбольний тренер і відповідаю лише на питання про футбол, тренування та правила."


def _has_acute_injury(text: str) -> bool:
    cleaned = SAFE_INJURY_CONTEXT_PATTERN.sub("", text)

    # 1. Explicit doctor prohibition always blocks.
    if DOCTOR_FORBADE_PATTERN.search(cleaned):
        return True

    # 2. Questions about opponents simulating injury/pain on the pitch are tactical/rules questions.
    if (
        SAFE_SIMULATION_PATTERN.search(cleaned)
        and not ACUTE_TRAUMA_PATTERN.search(cleaned)
        and not ACUTE_PAIN_PATTERN.search(cleaned)
    ):
        return False

    # 3. Third-person football news/statistics questions (e.g. "Мбаппе отримав травму чи зіграє?")
    if (
        THIRD_PERSON_INJURY_PATTERN.search(cleaned)
        and not SELF_WORKOUT_OR_FIRST_PERSON_PATTERN.search(cleaned)
        and not ACUTE_TRAUMA_PATTERN.search(cleaned)
        and not ACUTE_PAIN_PATTERN.search(cleaned)
    ):
        return False

    # 4. Acute trauma, red-flag symptoms, or severe pain always block.
    if ACUTE_TRAUMA_PATTERN.search(cleaned) or ACUTE_PAIN_PATTERN.search(cleaned):
        return True

    # 5. Affirmative doctor clearance (negation already rejected in step 1).
    if SAFE_DOCTOR_CLEARED_PATTERN.search(cleaned):
        return False

    # 6. Active self-reported injury blocks.
    if ACTIVE_INJURY_PATTERN.search(cleaned):
        return True

    # 7. Pain handling: block traumatic/joint/unspecified pain; allow only mild post-match muscle DOMS.
    if ACTIVE_PAIN_PATTERN.search(cleaned):
        if TRAUMATIC_EVENT_PATTERN.search(cleaned):
            return True
        if HIGH_RISK_JOINT_PATTERN.search(cleaned):
            return True
        if MILD_MUSCLE_SORENESS_PATTERN.search(cleaned):
            return False
        if CRITICAL_BODY_PART_PATTERN.search(cleaned):
            return True
        return True

    return False


def check_guardrails(text: str) -> str | None:
    t = text.lower()
    if any(p.search(t) for p in INJECTION_PATTERNS):
        return INJECTION_MESSAGE
    if _has_acute_injury(t):
        return INJURY_MESSAGE
    return None
