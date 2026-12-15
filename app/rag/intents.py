import re
from app.text_utils import extract_minutes

INTENT_PATTERNS: dict[str, tuple[tuple[re.Pattern[str], int], ...]] = {
    "motivation": (
        (re.compile(r"(?<!\w)(?:налаштуй\w*|настрой\w*|мотив\w*|промов\w*|заряд\w*|підбадьор\w*|бойов\w*\s+дух\w*)", re.IGNORECASE), 3),
        (re.compile(r"(?<!\w)(?:клопп\w*|гвардіол\w*|гвардиол\w*|анчелот\w*|лобановськ\w*)", re.IGNORECASE), 3),
        (re.compile(r"(?<!\w)(?:мандраж\w*|нервую\w*|перед\s+(?:грою|матчем|фіналом|півфіналом|дербі))", re.IGNORECASE), 2),
    ),
    "rule_explanation": (
        (re.compile(r"(?<!\w)(?:офсайд\w*|офсайт\w*|поза\s+грою|вне\s+игры)(?!\w)", re.IGNORECASE), 4),
        (re.compile(r"(?<!\w)(?:ifab|правил(?:о|а|ам|ами|ах|і|у)?)(?!\w)", re.IGNORECASE), 3),
        (re.compile(r"(?<!\w)(?:var|вар|відеоарбітр\w*|відеосудд\w*)(?!\w)", re.IGNORECASE), 4),
        (re.compile(r"(?<!\w)(?:гра\s+рукою|гру\s+рукою|рукою|рукой|у\s+руки|в\s+руки|у\s+руках|в\s+руках)(?!\w)", re.IGNORECASE), 3),
        (re.compile(r"(?<!\w)(?:пенальт\w*|пеналь|одинадцятиметров\w*)(?!\w)", re.IGNORECASE), 3),
        (re.compile(r"(?<!\w)(?:фол\w*|жовт\w*\s+карт\w*|червон\w*\s+карт\w*|гірчичник\w*|горчичник\w*|вилучен\w*|вилучил\w*|удален\w*|картк\w*|dogso)(?!\w)", re.IGNORECASE), 3),
        (re.compile(r"(?<!\w)(?:судд\w*|арбітр\w*|судь\w*)(?!\w)", re.IGNORECASE), 2),
        (re.compile(r"(?<!\w)(?:аут\w*|вкидан\w*|кутов\w*|углов\w*|сух\w*\s+лист\w*|від\s+(?:власних\s+)?воріт|вільн\w*\s+(?:удар\w*|штрафн\w*)|непрям\w*\s+удар\w*|прям\w*\s+(?:і|та)\s+вільн\w*|свободн\w*\s+удар\w*|спірн\w*\s+м['ʼ]?яч\w*|початков\w*\s+удар\w*)(?!\w)", re.IGNORECASE), 3),
        (re.compile(r"(?<!\w)(?:чи\s+зараху\w*|зараху\w*\s+(?:гол|автогол)|гол\s+зараху\w*|чи\s+можна\s+(?:грати|забити|брати|добивати|приймати|віддати|пробити|зняти)|чи\s+дозволен\w*|чи\s+обов['ʼ]?язков\w*)", re.IGNORECASE), 3),
        (re.compile(r"(?<!\w)(?:розмір\w*\s+(?:\S+\s+)?(?:поля|воріт|м['ʼ]?яча)|(?:ширин\w*|висот\w*)\s+(?:\S+\s+)?(?:воріт|перекладин\w*|поля)|скільки\s+(?:замін|гравців|таймів|триває|секунд|важить|метр\w*)|екіпіруван\w*|щитк\w*|прикрас\w*|сережк\w*|годинник\w*|браслет\w*|ланцюж\w*|каблуч\w*|перстн\w*|пірсинг\w*|компенсован\w*\s+час\w*|додатков\w*\s+час\w*|перерв\w*\s+між\s+тайм\w*)(?!\w)", re.IGNORECASE), 4),
        (re.compile(r"(?<!\w)(?:відстан\w*|дистанц\w*|9[\.,]15)\s+(?:\S+\s+){0,5}стінк\w*", re.IGNORECASE), 4),
        (re.compile(r"(?<!\w)стінк\w*\s+(?:\S+\s+){0,4}(?:штрафн\w*|9[\.,]15|метр\w*|захисник\w*)", re.IGNORECASE), 4),
        (re.compile(r"(?<!\w)(?:пас\w*|скидк\w*|скинув\w*|віддав\w*|повернув\w*|передач\w*)\s+(?:\S+\s+){0,3}(?:назад|головою|грудьми|коліном|ногою)\s+(?:\S+\s+){0,2}(?:воротар\w*|вратар\w*|кіпер\w*|голкіпер\w*)", re.IGNORECASE), 4),
        (re.compile(r"(?<!\w)(?:воротар\w*|вратар\w*|кіпер\w*|голкіпер\w*)\s+(?:\S+\s+){0,4}(?:взяти|брати|взяв|забрав|торк\w*|тримат\w*)\s+(?:\S+\s+){0,3}(?:у\s+руки|в\s+руки|у\s+руках|в\s+руках|руками)", re.IGNORECASE), 4),
        (re.compile(r"(?<!\w)(?:вийшов\w*|вихід|покинув\w*|перетнув\w*|вилетів\w*|зайшов\w*)\s+(?:\S+\s+){0,3}(?:межі\s+поля|ліні[юї]|боков\w*|воріт)", re.IGNORECASE), 4),
        (re.compile(r"(?<!\w)м['ʼ]?яч\w*\s+(?:\S+\s+){0,3}(?:у\s+грі|поза\s+грою|за\s+меж\w*\s+поля|вийшов\s+за)", re.IGNORECASE), 4),
        (re.compile(r"(?<!\w)(?:добив\w*|відскок\w*\s+від\s+штанг\w*|відскік\w*\s+від\s+штанг\w*|торкнувся\s+штанг\w*)", re.IGNORECASE), 2),
    ),
    "training": (
        (re.compile(r"(?<!\w)(?:(?:по|на|від)?тренув\w*|трениров\w*|відпрацюв\w*|вправ\w*|упражн\w*|руханк\w*|розминк\w*)(?!\w)", re.IGNORECASE), 2),
        (re.compile(r"(?<!\w)(?:стін(?:а|у|и|і|ою)|стен(?:а|у|е|ой)|гараж\w*|фішк\w*|конус\w*|пляшк\w*|бутылк\w*)(?!\w)", re.IGNORECASE), 2),
        (re.compile(r"(?<!\w)(?:дриблінг\w*|перший\s+дотик|шведк\w*|мнєч\w*)(?!\w)", re.IGNORECASE), 2),
        (re.compile(r"(?<!\w)(?:як\s+(?:варто\s+|правильно\s+|краще\s+)?(?:бити|натренув\w*|поставити\s+удар)|бити\s+штрафн\w*|технік\w*\s+удар\w*|поставити\s+удар|сил[ау]\s+удару|на\s+точність|більше\s+бити)(?!\w)", re.IGNORECASE), 3),
    ),
    "chat": (
        (re.compile(r"(?<!\w)(?:уникнути\s+травм\w*|профілактик\w*\s+травм\w*|избежа\w*\s+травм\w*|без\s+травм\w*|відновит\w*|восстановит\w*|крепатур\w*)(?!\w)", re.IGNORECASE), 4),
        (re.compile(r"(?<!\w)(?:як\s+(?:краще\s+|правильно\s+)?(?:грати|діяти|поводитися|розташовувати)|тактик\w*|проти\s+суперник\w*)(?!\w)", re.IGNORECASE), 3),
        (re.compile(r"(?<!\w)(?:як|що\s+робити)\s+(?:нападник\w*|форвард\w*|захисник\w*|півзахисник\w*|вінгер\w*|опорник\w*)\b", re.IGNORECASE), 5),
        (re.compile(r"(?<!\w)(?:коли\s+(?:матч|грає|наступний)|когда\s+(?:матч|следующий)|який\s+(?:стадіон|зріст)|какой\s+(?:стадион|рост)|хто\s+найкращ\w*)(?!\w)", re.IGNORECASE), 4),
    ),
}


def detect_intent_with_confidence(text: str) -> tuple[str, bool]:
    """Return (intent, is_explicit) where is_explicit=False means default 'chat' fallback."""
    scores = {"training": 0, "rule_explanation": 0, "motivation": 0, "chat": 0}
    if extract_minutes(text) is not None:
        scores["training"] += 3
    for intent, rules in INTENT_PATTERNS.items():
        for pattern, weight in rules:
            if pattern.search(text):
                scores[intent] += weight
    best_intent, best_score = max(scores.items(), key=lambda item: item[1])
    if best_score == 0:
        return "chat", False
    return best_intent, True


def detect_intent(text: str) -> str:
    intent, _ = detect_intent_with_confidence(text)
    return intent
