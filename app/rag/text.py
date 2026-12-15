from collections import Counter
import re

SLANG_MAP = (
    (re.compile(r"(?<!\w)шведк\w*", re.IGNORECASE), "зовнішня частина стопи прийом пас"),
    (re.compile(r"(?<!\w)(?:щічк|щечк)\w*", re.IGNORECASE), "внутрішня сторона стопи пас удар"),
    (re.compile(r"(?<!\w)(?:мнєч|мяч)\w*", re.IGNORECASE), "м'яч"),
    (re.compile(r"(?<!\w)(?:поза\s+грою|вне\s+игры|офсайт\w*)", re.IGNORECASE), "офсайд правило 11"),
    (re.compile(r"(?<!\w)рукой(?!\w)", re.IGNORECASE), "рукою рука правило 12"),
    (re.compile(r"(?<!\w)(?:пенальти|пеналь|11-метров\w*|з\s+точки|на\s+точку)", re.IGNORECASE), "пенальті правило 14 одинадцятиметровий"),
    (re.compile(r"(?<!\w)(?:гірчичник|горчичник)\w*", re.IGNORECASE), "жовта картка фол правило 12"),
    (re.compile(r"(?<!\w)удален\w*", re.IGNORECASE), "вилучення червона картка правило 12"),
    (re.compile(r"(?<!\w)красн\w*\s+карточ\w*", re.IGNORECASE), "червона картка вилучення правило 12"),
    (re.compile(r"(?<!\w)(?:вратар|кіпер|кипер|голкіпер|голкипер)\w*", re.IGNORECASE), "воротар"),
    (re.compile(r"(?<!\w)защитник\w*", re.IGNORECASE), "захисник оборона відбір"),
    (re.compile(r"(?<!\w)полузащитник\w*", re.IGNORECASE), "півзахисник сканування центр поля"),
    (re.compile(r"(?<!\w)опорник\w*", re.IGNORECASE), "півзахисник сканування перекриття"),
    (re.compile(r"(?<!\w)(?:нападающ|вінгер|вингер)\w*", re.IGNORECASE), "нападник форвард пресинг відкривання"),
    (re.compile(r"(?<!\w)бутылк\w*", re.IGNORECASE), "пляшки фішки конуси дриблінг"),
    (re.compile(r"(?<!\w)стен(?:а|у|е|ой)(?!\w)", re.IGNORECASE), "стіна перший дотик передача"),
    (re.compile(r"(?<!\w)(?:відскік|отскок)\w*", re.IGNORECASE), "відскок рикошет"),
    (re.compile(r"(?<!\w)перекладин\w*", re.IGNORECASE), "поперечина штанга"),
    (re.compile(r"(?<!\w)стойк\w*", re.IGNORECASE), "стійка штанга"),
    (re.compile(r"(?<!\w)(?:углов\w*|сух\w*\s+лист\w*)", re.IGNORECASE), "кутовий правило 17"),
    (re.compile(r"(?<!\w)свободн\w*\s+удар\w*", re.IGNORECASE), "вільний удар правило 13"),
    (re.compile(r"(?<!\w)(?:судь\w*|відеоарбітр\w*|відеосудд\w*)", re.IGNORECASE), "суддя арбітр var"),
    (re.compile(r"(?<!\w)бровк\w*", re.IGNORECASE), "бокова лінія асистент арбітра прапорець"),
    (re.compile(r"(?<!\w)автогол\w*", re.IGNORECASE), "гол власні ворота"),
    (re.compile(r"(?<!\w)футболк\w*", re.IGNORECASE), "неспортивна поведінка жовта картка фол правило 12"),
)

STEM_SUFFIXES = (
    "ування", "ювання", "ання", "яння", "ення", "іння",
    "итися", "атися", "ятися", "еться", "ються", "аться",
    "ського", "ському", "ською", "ський", "ських", "ським",
    "ового", "овому", "овою", "овий", "ових", "овим",
    "ного", "ному", "ною", "ний", "них", "ним",
    "ого", "ому", "ими", "іми", "ами", "ями",
    "ові", "еві", "єві",
    "ити", "ати", "яти", "ути", "ети", "іти",
    "ать", "ять", "ить", "еть", "ють", "уть",
    "ів", "їв", "ей", "ою", "ею", "єю",
    "ам", "ям", "ом", "ем", "ах", "ях",
    "ий", "ій", "ой", "ую", "юю", "их", "іх", "им", "ім",
    "ої", "еї", "ія", "ію", "ії", "ие", "ые", "ый",
    "а", "я", "о", "е", "є", "и", "і", "ї", "у", "ю", "ы", "ь",
)

STOP_WORDS = {
    "що", "таке", "такий", "таким", "така", "такі", "як", "який", "яка", "яке", "які",
    "для", "про", "при", "від", "під", "над", "між", "через", "після", "перед",
    "чи", "або", "але", "тоді", "коли", "якщо", "буде", "бути", "це", "той", "ця", "ці",
    "він", "вона", "вони", "його", "її", "їх", "можна", "може", "треба", "потрібно",
    "поясни", "розкажи", "скажи", "підкажи", "простими", "простою", "словами", "слово",
    "новачка", "новачку", "вважається", "футбол", "футболі", "футболу", "футболом",
    "что", "такое", "как", "какой", "можно", "когда", "если", "это", "простыми", "словами",
    "объясни", "расскажи", "новичка", "считается", "футболе", "футбола",
}


def stem_token(tok: str) -> str:
    if len(tok) < 4 or tok.isdigit():
        return tok
    for suffix in STEM_SUFFIXES:
        if tok.endswith(suffix) and len(tok) - len(suffix) >= 3:
            return tok[: -len(suffix)]
    return tok


def normalize_text(text: str) -> str:
    lowered = text.lower()
    extras = [expansion for pattern, expansion in SLANG_MAP if pattern.search(lowered)]
    merged = lowered + (" " + " ".join(extras) if extras else "")
    return re.sub(r"[^\w\s'ʼ-]", " ", merged)


def tokenize(text: str) -> list[str]:
    norm = normalize_text(text)
    tokens: list[str] = []
    for raw in norm.split():
        cleaned = raw.strip("-'ʼ")
        if len(cleaned) < 2 or cleaned in STOP_WORDS:
            continue
        stemmed = stem_token(cleaned)
        if stemmed in STOP_WORDS:
            continue
        tokens.append(stemmed)
        if stemmed != cleaned:
            tokens.append(cleaned)
    return tokens


def char_ngrams(text: str, n: int = 3) -> Counter[str]:
    compact = re.sub(r"\s+", " ", normalize_text(text)).strip()
    padded = f" {compact} "
    if len(padded) < n:
        return Counter([padded]) if padded else Counter()
    return Counter(padded[i : i + n] for i in range(len(padded) - n + 1))
