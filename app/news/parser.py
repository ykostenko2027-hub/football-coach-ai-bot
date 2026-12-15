import re
import xml.etree.ElementTree as ET
from bs4 import BeautifulSoup
import httpx
from app.news.storage import FILTER_CATALOG, UserNewsPrefs

UK_TO_EN = {
    "а": "a", "б": "b", "в": "v", "г": "h", "ґ": "g", "д": "d", "е": "e",
    "є": "ye", "ж": "zh", "з": "z", "и": "y", "і": "i", "ї": "yi", "й": "y",
    "к": "k", "л": "l", "м": "m", "н": "n", "о": "o", "п": "p", "р": "r",
    "с": "s", "т": "t", "у": "u", "ф": "f", "х": "kh", "ц": "ts", "ч": "ch",
    "ш": "sh", "щ": "shch", "ь": "", "ю": "yu", "я": "ya", "ы": "y", "э": "e",
}

TRUSTED_SEARCH_DOMAINS = (
    "(site:ua.tribuna.com OR site:sport.ua OR site:bbc.com/sport "
    "OR site:espn.com OR site:theguardian.com OR site:skysports.com)"
)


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


def expand_keywords(prefs: UserNewsPrefs) -> list[tuple[str, list[str]]]:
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


def filter_items_by_prefs(raw_items: list[dict], prefs: UserNewsPrefs) -> list[dict]:
    kw_pairs = expand_keywords(prefs)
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
    matched.sort(key=lambda x: len(x.get("matched_tags", [])), reverse=True)
    return matched


def fetch_trusted_feeds(
    sources: list[dict],
    custom_tags: list[str] | None = None,
    timeout_s: float = 4.5,
) -> list[dict]:
    collected: list[dict] = []
    seen_titles: set[str] = set()
    headers = {"User-Agent": "Mozilla/5.0 PocketFootballCoachBot/1.0"}
    with httpx.Client(timeout=timeout_s, follow_redirects=True) as client:
        for tag in (custom_tags or [])[:3]:
            lat = transliterate_to_latin(tag)
            q_terms = f'"{tag}" OR "{lat}"' if lat != tag.lower() else f'"{tag}"'
            params = httpx.QueryParams(
                {"q": f"{q_terms} {TRUSTED_SEARCH_DOMAINS}", "hl": "uk", "gl": "UA", "ceid": "UA:uk"}
            )
            try:
                r = client.get(f"https://news.google.com/rss/search?{params}", headers=headers)
                if r.status_code == 200:
                    for item in parse_rss_xml(r.text, "Перевірені джерела", limit=6):
                        key = item["title"].lower()[:70]
                        if key not in seen_titles:
                            seen_titles.add(key)
                            item["trust_tier"] = "Tier 1 (Пошук за тегом)"
                            collected.append(item)
            except Exception:
                continue

        for src in sources:
            try:
                resp = client.get(src["feed_url"], headers=headers)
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
    return collected
