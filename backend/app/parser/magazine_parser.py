from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

# ---------------------------------------------------------------------------
# Month lookup tables (multilingual, case-insensitive)
# ---------------------------------------------------------------------------

MONTH_NAMES: dict[str, int] = {}

_MONTH_DATA: dict[str, list[str]] = {
    # English
    "en": [
        "january", "february", "march", "april", "may", "june",
        "july", "august", "september", "october", "november", "december",
    ],
    # French
    "fr": [
        "janvier", "février", "mars", "avril", "mai", "juin",
        "juillet", "août", "septembre", "octobre", "novembre", "décembre",
    ],
    # German
    "de": [
        "januar", "februar", "märz", "april", "mai", "juni",
        "juli", "august", "september", "oktober", "november", "dezember",
    ],
    # Spanish
    "es": [
        "enero", "febrero", "marzo", "abril", "mayo", "junio",
        "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre",
    ],
    # Italian
    "it": [
        "gennaio", "febbraio", "marzo", "aprile", "maggio", "giugno",
        "luglio", "agosto", "settembre", "ottobre", "novembre", "dicembre",
    ],
}

# 3-letter abbreviations per language
_MONTH_ABBREVS: dict[str, list[str]] = {
    "en": [
        "jan", "feb", "mar", "apr", "may", "jun",
        "jul", "aug", "sep", "oct", "nov", "dec",
    ],
    "fr": [
        "jan", "fév", "mar", "avr", "mai", "jun",
        "jul", "aoû", "sep", "oct", "nov", "déc",
    ],
    "de": [
        "jan", "feb", "mär", "apr", "mai", "jun",
        "jul", "aug", "sep", "okt", "nov", "dez",
    ],
    "es": [
        "ene", "feb", "mar", "abr", "may", "jun",
        "jul", "ago", "sep", "oct", "nov", "dic",
    ],
    "it": [
        "gen", "feb", "mar", "apr", "mag", "giu",
        "lug", "ago", "set", "ott", "nov", "dic",
    ],
}


def _strip_accents(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", text)
    return "".join(c for c in nfkd if not unicodedata.combining(c))


def _build_month_lookup() -> dict[str, int]:
    lookup: dict[str, int] = {}
    for _lang, names in _MONTH_DATA.items():
        for idx, name in enumerate(names, start=1):
            lookup[name.lower()] = idx
            stripped = _strip_accents(name.lower())
            if stripped != name.lower():
                lookup[stripped] = idx
    for _lang, abbrevs in _MONTH_ABBREVS.items():
        for idx, abbr in enumerate(abbrevs, start=1):
            lookup[abbr.lower()] = idx
            stripped = _strip_accents(abbr.lower())
            if stripped != abbr.lower():
                lookup[stripped] = idx
    return lookup


MONTH_NAMES = _build_month_lookup()

# ---------------------------------------------------------------------------
# Quality mapping
# ---------------------------------------------------------------------------

_QUALITY_MAP: dict[str, str] = {
    "truepdf": "truepdf",
    "true pdf": "truepdf",
    "retail": "retail",
    "scan": "scan",
    "hq": "pdf_hq",
    "pdf-hq": "pdf_hq",
    "pdf hq": "pdf_hq",
    "high quality": "pdf_hq",
    "lq": "pdf_lq",
    "pdf-lq": "pdf_lq",
    "pdf lq": "pdf_lq",
    "low quality": "pdf_lq",
}

# ---------------------------------------------------------------------------
# Language mapping
# ---------------------------------------------------------------------------

_LANGUAGE_MAP: dict[str, str] = {
    "french": "french",
    "fr": "french",
    "english": "english",
    "en": "english",
    "german": "german",
    "de": "german",
    "spanish": "spanish",
    "es": "spanish",
    "italian": "italian",
    "it": "italian",
    "multi": "multi",
}

# ---------------------------------------------------------------------------
# Supported extensions
# ---------------------------------------------------------------------------

_EXTENSIONS: set[str] = {"pdf", "epub", "cbr", "cbz"}

# ---------------------------------------------------------------------------
# ParseResult dataclass
# ---------------------------------------------------------------------------


@dataclass
class ParseResult:
    title: str = ""
    number: int | None = None
    volume: int | None = None
    year: int | None = None
    month: int | None = None
    day: int | None = None
    language: str = "unknown"
    quality: str = "unknown"
    format: str = "unknown"
    is_special: bool = False
    release_group: str | None = None
    raw_filename: str = ""
    # Champs extension IA (jamais remplis par le parser filename —
    # peuplés par le pipeline vision + arbiter quand des zones tagged
    # correspondantes sont définies sur le magazine).
    subtitle: str | None = None
    price: str | None = None
    issn: str | None = None


# ---------------------------------------------------------------------------
# Main parser
# ---------------------------------------------------------------------------

# Pre-compiled regexes
_RE_EXTENSION = re.compile(r"\.(" + "|".join(_EXTENSIONS) + r")$", re.IGNORECASE)

# Release group: text in parentheses or square brackets at the very end
_RE_RELEASE_GROUP = re.compile(r"[\(\[]\s*([^\)\]]+?)\s*[\)\]]\s*$")

# Quality keywords pattern (order matters: longer first)
_QUALITY_KEYWORDS = sorted(_QUALITY_MAP.keys(), key=len, reverse=True)
_RE_QUALITY = re.compile(
    r"\b(" + "|".join(re.escape(k) for k in _QUALITY_KEYWORDS) + r")\b",
    re.IGNORECASE,
)

# Language keywords pattern.
#
# Long-form names ("french", "german", …) match as plain words.
# Two-letter codes ("fr", "de", "en", "es", "it") MUST sit inside
# brackets / parens or follow a ``lang:`` / ``language:`` prefix —
# otherwise the regex matches the French preposition "de" in
# "60 Millions de Consommateurs" and tags it as German. Same
# rationale for "en" (= "in" in French), "it" (English pronoun),
# "es" (Spanish verb form).
#
# Both groups feed the same `.group(1)` slot so the caller's
# ``_LANGUAGE_MAP[match.group(1).lower()]`` lookup keeps working
# unchanged — we use a non-capturing wrapper around the alternation.
_LONG_LANG_KEYWORDS = sorted(
    (k for k in _LANGUAGE_MAP if len(k) > 2), key=len, reverse=True
)
_SHORT_LANG_KEYWORDS = sorted(
    (k for k in _LANGUAGE_MAP if len(k) == 2), key=len, reverse=True
)
_RE_LANGUAGE = re.compile(
    r"(?:"
    # 1) Long names anywhere — unambiguous.
    r"\b(" + "|".join(re.escape(k) for k in _LONG_LANG_KEYWORDS) + r")\b"
    r"|"
    # 2) Short codes only when bracketed / parenthesised /
    #    prefixed with ``lang:`` / ``language:``.
    r"(?:[\[\(]|\blang(?:uage)?\s*[:=]\s*)"
    r"(" + "|".join(re.escape(k) for k in _SHORT_LANG_KEYWORDS) + r")"
    r"(?=[\]\)\s,;.]|$)"
    r")",
    re.IGNORECASE,
)

# Hors-serie / special markers
_RE_SPECIAL = re.compile(
    r"\b(hors[\s-]?s[eé]rie|hs|sp[eé]cial|special)\b",
    re.IGNORECASE,
)

# Issue number patterns (order matters)
# Use negative lookbehind (?<![a-zA-Zà-ÿ]) to avoid matching the trailing
# letter of words like "Parisien" as "N<number>".
_RE_ISSUE = re.compile(
    r"(?:"
    r"(?<![a-zA-Z\u00C0-\u024F])[Nn][\s.]?(\d+)(?:\s*[-–]\s*(\d+))?"  # N1285, N 1285, N.1285
    r"|[Ii]ssue\s+(\d+)"                      # Issue 12
    r"|#(\d+)"                                 # #42
    r"|(?<![a-zA-Z\u00C0-\u024F])[Nn][oO]\.?\s*(\d+)"  # No.5, No 5
    r"|[Nn]um[eé]ro\s+(\d+)"                   # Numero 10
    r"|[Nn]r\.?\s*(\d+)"                        # Nr.5, Nr 5
    r")",
    re.IGNORECASE,
)

# Volume patterns
_RE_VOLUME = re.compile(
    r"(?:"
    r"[Vv]ol(?:ume)?\.?\s*(\d+)"   # Vol.3, Volume 5, Vol 3
    r"|[Vv](\d+)"                   # V2
    r")",
    re.IGNORECASE,
)

# Full date pattern: 2025-03-27, 2025/03/27, or 2025.03.27
_RE_YEAR_MONTH_DAY = re.compile(r"\b((?:19|20)\d{2})[-/.](0[1-9]|1[0-2])[-/.](0[1-9]|[12]\d|3[01])\b")

# Day-month-year FR/EU format: 27-03-2025, 27/03/2025, 27.03.2025.
# Testé APRÈS _RE_YEAR_MONTH_DAY pour ne pas confondre 2025-03-27
# (YMD) avec 27-03-2025 (DMY) — le pattern YMD est strict sur année
# en préfixe donc pas d'overlap possible. Priorité FR (jour d'abord)
# parce que la base d'uploaders française est majoritaire côté user ;
# une valeur DD > 12 tranche naturellement (ex "20.08.2026" ne peut
# être que 20 août). Pour DD ≤ 12 (ambigu FR vs US), on garde FR par
# défaut. Format US strict "MM-DD-YYYY" est déjà couvert par les
# templates de query côté search (pas besoin de le parser en retour).
_RE_DAY_MONTH_YEAR = re.compile(
    r"\b(0?[1-9]|[12]\d|3[01])[-/.](0?[1-9]|1[0-2])[-/.]((?:19|20)\d{2})\b"
)

# Year-month pattern: 2025-03, 2025/03, or 2025.03
_RE_YEAR_MONTH = re.compile(r"\b((?:19|20)\d{2})[-/.](0[1-9]|1[0-2])\b")

# Day-month-year with month name: "27 Février 2025", "27 Feb 2025"
# Built dynamically after month name lookup is ready (see below)

# Month-year as scene and Usenet releases write it: 01.2027
_RE_MONTH_YEAR = re.compile(r"\b(0[1-9]|1[0-2])[-/.]((?:19|20)\d{2})\b")

# Standalone year
_RE_YEAR = re.compile(r"\b((?:19|20)\d{2})\b")

# Month name pattern built from the lookup keys (sorted longest first to
# prevent partial matches).
_month_keys_sorted = sorted(MONTH_NAMES.keys(), key=len, reverse=True)
_RE_MONTH_NAME = re.compile(
    r"\b(" + "|".join(re.escape(m) for m in _month_keys_sorted) + r")\b",
    re.IGNORECASE,
)


def _normalize_separators(text: str) -> str:
    # Replace underscores with spaces
    text = text.replace("_", " ")
    # Replace dots unless between two digits (preserve "3.5" style numbers)
    text = re.sub(r"(?<!\d)\.|\.(?!\d)", " ", text)
    # Strip ordinal suffixes attachés aux nombres jour : "1er", "1st",
    # "2nd", "3rd", "4th"… ("1er Août" → "1 Août" reconnu par les
    # patterns date). Case-insensitive, borne à \d+ pour éviter de
    # tronquer un mot ordinaire qui commencerait par les mêmes lettres.
    text = re.sub(
        r"(\d+)(?:er|ère|ere|nd|rd|st|th|e|ème|eme)\b",
        r"\1",
        text,
        flags=re.IGNORECASE,
    )
    # Collapse multiple spaces
    text = re.sub(r"\s+", " ", text).strip()
    return text


_RE_USENET_SUBJECT = re.compile(
    r'\[\s*\d+\s*/\s*\d+\s*\]\s*-?\s*"([^"]+\.(?:pdf|epub|cbz|cbr))"', re.IGNORECASE,
)


def _consume(text: str, pattern: re.Pattern[str]) -> tuple[str, re.Match[str] | None]:
    m = pattern.search(text)
    if m:
        text = text[:m.start()] + " " + text[m.end():]
        text = re.sub(r"\s+", " ", text).strip()
    return text, m


def parse_magazine_filename(filename: str) -> ParseResult:
    result = ParseResult(raw_filename=filename)

    try:
        working = filename

        # 0. A Usenet subject ('tag [1/4] - "name.pdf"'): only the quoted file
        #    name describes the issue; the part counter reads as a date.
        if posted := _RE_USENET_SUBJECT.search(working):
            working = posted.group(1)

        # 1. Remove extension and detect format
        ext_match = _RE_EXTENSION.search(working)
        if ext_match:
            result.format = ext_match.group(1).lower()
            working = working[:ext_match.start()]

        # 2. Normalize separators
        working = _normalize_separators(working)

        # 3. Extract release group: text after a format tag at the end
        #    e.g. "CBZ-PTP", "[PDF]-G11DF3" → format + group
        #    or parentheses/brackets at the end
        _format_group = re.search(
            r"[\[\(]?(PDF|CBZ|CBR|EPUB)[\]\)]?[-\s]+([\w]+)$", working, re.IGNORECASE,
        )
        if _format_group:
            if result.format == "unknown":
                result.format = _format_group.group(1).lower()
            result.release_group = _format_group.group(2).strip()
            working = working[:_format_group.start()].strip()
        else:
            rg_match = _RE_RELEASE_GROUP.search(working)
            if rg_match:
                candidate = rg_match.group(1).strip()
                # Check if this is actually a quality keyword, not a release group
                if candidate.lower() in _QUALITY_MAP:
                    result.quality = _QUALITY_MAP[candidate.lower()]
                else:
                    result.release_group = candidate
                working = working[:rg_match.start()].strip()

        # 3b. Remove standalone format tags (e.g. "[PDF]", "(CBZ)")
        working = re.sub(
            r"\b(PDF|CBZ|CBR|EPUB)\b", "", working, flags=re.IGNORECASE,
        )
        working = re.sub(r"\s+", " ", working).strip()

        # 4. Extract quality keywords
        working, q_match = _consume(working, _RE_QUALITY)
        if q_match:
            result.quality = _QUALITY_MAP[q_match.group(1).lower()]

        # 5. Extract language keywords
        #    We need to be careful not to match language codes that are part
        #    of month abbreviations (e.g., "mai" should not match "it").
        #    Process on a working copy; search from longest keyword first.
        working, l_match = _consume(working, _RE_LANGUAGE)
        if l_match:
            # Either group 1 (long form) or group 2 (short code) was
            # captured — never both, never neither.
            keyword = (l_match.group(1) or l_match.group(2) or "").lower()
            if keyword in _LANGUAGE_MAP:
                result.language = _LANGUAGE_MAP[keyword]

        # 6. Extract hors-serie markers
        working, s_match = _consume(working, _RE_SPECIAL)
        if s_match:
            result.is_special = True

        # 7. Extract issue number
        working, i_match = _consume(working, _RE_ISSUE)
        if i_match:
            # Find the first non-None group
            for g in i_match.groups():
                if g is not None:
                    result.number = int(g)
                    break

        # 8. Extract volume
        working, v_match = _consume(working, _RE_VOLUME)
        if v_match:
            for g in v_match.groups():
                if g is not None:
                    result.volume = int(g)
                    break

        # 9. Extract date
        # Try full date format first (2025-03-27)
        working, ymd_match = _consume(working, _RE_YEAR_MONTH_DAY)
        if ymd_match:
            result.year = int(ymd_match.group(1))
            result.month = int(ymd_match.group(2))
            result.day = int(ymd_match.group(3))
        else:
            # Try day-month-year FR (27-03-2025, 20.08.2026, 20/08/2026).
            # Format ultra-répandu chez les uploaders FR — sans ce
            # pattern, "Le.Monde.Du.02.08.2026" ne récupérait que
            # year=2026 → le filtre date-match du pipeline le laissait
            # passer comme "info partielle" et polluait le ranker IA.
            working, dmy_match = _consume(working, _RE_DAY_MONTH_YEAR)
            if dmy_match:
                result.day = int(dmy_match.group(1))
                result.month = int(dmy_match.group(2))
                result.year = int(dmy_match.group(3))
            else:
                # Try year-month format (2025-03)
                working, ym_match = _consume(working, _RE_YEAR_MONTH)
                if ym_match:
                    result.year = int(ym_match.group(1))
                    result.month = int(ym_match.group(2))
                elif my_match := _RE_MONTH_YEAR.search(working):
                    working, my_match = _consume(working, _RE_MONTH_YEAR)
                    result.month = int(my_match.group(1))
                    result.year = int(my_match.group(2))
                else:
                    # Extract year first (standalone 4-digit year)
                    working, y_match = _consume(working, _RE_YEAR)
                    if y_match:
                        result.year = int(y_match.group(1))

                    # Only try month name extraction if a year was found
                    # (prevents false matches like "Mag" → Italian May)
                    if result.year is not None:
                        working_lower = working.lower()
                        mn_match = _RE_MONTH_NAME.search(working_lower)
                        if mn_match:
                            month_str = mn_match.group(1).lower()
                            month_val = MONTH_NAMES.get(month_str) or MONTH_NAMES.get(
                                _strip_accents(month_str)
                            )
                            if month_val:
                                result.month = month_val
                                working = (
                                    working[:mn_match.start()]
                                    + " "
                                    + working[mn_match.end():]
                                )
                                working = re.sub(r"\s+", " ", working).strip()

                    # Try "day month_name year" pattern: "27 Février 2025"
                    if result.year is not None and result.month is not None and result.day is None:
                        # Look for a bare day number near the month name
                        day_match = re.search(r"\b(0?[1-9]|[12]\d|3[01])\b", working)
                        if day_match:
                            candidate = int(day_match.group(1))
                            if 1 <= candidate <= 31:
                                result.day = candidate
                                working = working[:day_match.start()] + " " + working[day_match.end():]
                                working = re.sub(r"\s+", " ", working).strip()

        # 10. Remaining tokens = title
        # Clean up dashes/hyphens at boundaries
        title = working.strip(" -–")
        # Collapse whitespace
        title = re.sub(r"\s+", " ", title).strip(" -–,;")

        # 11. Fallback: if no issue number found, check for a bare trailing
        #     number in the title (e.g. "Picsou Magazine 328")
        if result.number is None and title:
            bare_trail = re.search(r"\s(\d{1,5})$", title)
            if bare_trail:
                number = int(bare_trail.group(1))
                title = title[:bare_trail.start()].strip(" -–,;")
                # "December 2025 - January 2026": the leftover is a second year.
                if not (result.year and 1900 <= number <= 2099):
                    result.number = number

        result.title = title

    except Exception:
        # Parser should never crash on malformed input
        pass

    return result


# ---------------------------------------------------------------------------
# Fuzzy title matching
# ---------------------------------------------------------------------------


def normalize_title(title: str) -> str:
    text = title.lower()
    # Strip accents
    text = _strip_accents(text)
    # Remove articles (French and English)
    text = re.sub(r"\b(le|la|les|l'|the|a|an)\b", "", text)
    # Collapse whitespace
    text = re.sub(r"\s+", " ", text).strip()
    return text


def fuzzy_match_title(
    parsed_title: str,
    known_titles: list[str],
    threshold: float = 80.0,
) -> tuple[str, float] | None:
    from rapidfuzz import process
    from rapidfuzz.fuzz import WRatio

    if not parsed_title or not known_titles:
        return None

    normalized_parsed = normalize_title(parsed_title)
    normalized_known = {normalize_title(t): t for t in known_titles}

    result = process.extractOne(
        normalized_parsed,
        list(normalized_known.keys()),
        scorer=WRatio,
    )
    if result is None:
        return None

    best_norm, score, _idx = result
    if score >= threshold:
        return normalized_known[best_norm], score
    return None
