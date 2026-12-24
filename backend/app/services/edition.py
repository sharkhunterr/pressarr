"""Which edition of a magazine a release is, for English-reading libraries."""

from __future__ import annotations

import re

USA, UK, ENGLISH = 0, 1, 2

_USA = re.compile(r"(?<![A-Za-z])(?:(?i:usa)|US|U S)(?![A-Za-z])")
_UK = re.compile(r"(?<![A-Za-z])UK(?![A-Za-z])", re.IGNORECASE)

# Country, language and month words that mark a non-English edition. Words
# that are also English ("mars", "april", "september") are left out.
_FOREIGN = re.compile(
    r"\b("
    r"italia|italiano|italian|italy|france|french|fran[cç]ais|deutschland|deutsch|german|germany|"
    r"espa[nñ]a|espa[nñ]ol|spanish|spain|portugal|portuguese|portugu[eê]s|brasil|brazil|"
    r"nederland|netherlands|dutch|holland|polska|poland|polish|russia|russian|china|chinese|"
    r"japan|japanese|korea|korean|thailand|thai|t[uü]rkiye|turkey|turkish|greece|greek|"
    r"rom[aâ]nia|romanian|bulgaria|bulgarian|croatia|hrvatska|serbia|srbija|slovenia|slovenija|"
    r"czech|[cč]esko|hungary|magyarorsz[aá]g|lithuania|latvia|estonia|finland|sverige|sweden|"
    r"norge|norway|danmark|denmark|hebrew|arabic|indonesia|latinoam[eé]rica|vietnam|ukraine|"
    r"gennaio|febbraio|marzo|aprile|maggio|giugno|luglio|agosto|settembre|ottobre|novembre|dicembre|"
    r"janvier|f[eé]vrier|avril|juin|juillet|ao[uû]t|septembre|octobre|d[eé]cembre|"
    r"januar|februar|m[aä]rz|oktober|dezember|"
    r"enero|febrero|abril|mayo|junio|julio|septiembre|octubre|noviembre|diciembre|"
    r"janeiro|fevereiro|mar[cç]o|maio|junho|julho|setembro|outubro|novembro|dezembro"
    r")\b",
    re.IGNORECASE,
)

# Sister publications that share a name but are a different magazine.
_SIBLINGS = re.compile(r"\b(kids|junior|history|traveller|traveler)\b", re.IGNORECASE)


def _strip_magazine_title(release: str, magazine_title: str) -> str:
    """Release name without the magazine's own words ("India Today")."""
    text = re.sub(r"[._]+", " ", release)
    for word in re.findall(r"\w+", magazine_title):
        text = re.sub(rf"\b{re.escape(word)}\b", " ", text, flags=re.IGNORECASE)
    return text


def edition_of(release: str, magazine_title: str) -> tuple[int | None, str]:
    """(rank, label). Lower ranks are preferred; None means not English."""
    text = _strip_magazine_title(release, magazine_title)
    if _USA.search(text):
        return USA, "USA"
    if _UK.search(text):
        return UK, "UK"
    foreign = _FOREIGN.search(text)
    if foreign:
        return None, foreign.group(1)
    return ENGLISH, "English"


def sibling_publication(
    release: str, magazine_title: str, frequency: str | None = None
) -> str | None:
    """The word showing the release is a sister title, if any."""
    # A newspaper's "<title> Magazine" is its supplement, not the daily.
    words = re.findall(r"\w+", magazine_title)
    if words[:1] and words[0].lower() == "the":
        words = words[1:]
    if (
        (frequency or "").strip().lower() in ("daily", "quotidien")
        and words
        and "magazine" not in magazine_title.lower()
        and re.search(
            r"\b" + r"[\W_]+".join(map(re.escape, words)) + r"[\W_]+magazine(?![A-Za-z])",
            release,
            re.IGNORECASE,
        )
    ):
        return "magazine"
    text = _strip_magazine_title(release, magazine_title)
    if re.search(r"\btravell?er\b", magazine_title, re.IGNORECASE):
        text = re.sub(r"\btravell?er\b", " ", text, flags=re.IGNORECASE)
    match = _SIBLINGS.search(text)
    return match.group(1) if match else None
