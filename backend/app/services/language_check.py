"""Which language a downloaded issue is written in, read from its own text.

Release names often say nothing ("National Geographic - 12.2026" was the German edition).
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections import Counter
from pathlib import Path

logger = logging.getLogger(__name__)

# Everyday words that belong to one of these languages only.
_WORDS = {
    "en": "the and of with that for from this are was have their they which its about",
    "de": "der und das ist nicht mit ein eine von auf sich auch für werden sind dem",
    "fr": "le les des est une dans pour qui sur avec pas au du sont cette",
    "es": "el los las y por con pero más sus del está como para una",
    "it": "il gli che della sono nella anche più delle questo alla dei",
    "nl": "het een van niet zijn ook voor met dat naar worden deze bij maar",
    "pt": "não uma dos das com são mais pelo sua ao às também",
}
_LANGUAGE_OF = {word: code for code, words in _WORDS.items() for word in words.split()}

_MAX_PAGES = 30
_MIN_HITS = 80
_LEAD = 2


def wanted_language(magazine, config) -> str:
    """The magazine's own language, else the preferred edition language; "" for any.

    Always "" while no edition language is preferred: a magazine's language is often filled
    in by metadata lookup, and a wrong one would refuse and blocklist good files.
    """
    preferred = getattr(config, "wanted_search_edition_language", "")
    if not preferred:
        return ""
    return (getattr(magazine, "language", None) or preferred).lower()


def detect_language(path: str | Path) -> str | None:
    """A language code, or None when the text does not clearly say (scans, mixed, unreadable)."""
    try:
        import fitz

        with fitz.open(str(path)) as doc:
            step = max(1, len(doc) // _MAX_PAGES)
            text = " ".join(doc[i].get_text() for i in range(0, len(doc), step))
    except Exception:
        logger.warning("Could not read the text of %s", path, exc_info=True)
        return None

    hits = Counter(
        _LANGUAGE_OF[word] for word in re.findall(r"[^\W\d_]+", text.lower()) if word in _LANGUAGE_OF
    )
    ranked = hits.most_common(2)
    if not ranked or ranked[0][1] < _MIN_HITS:
        return None
    if len(ranked) > 1 and ranked[0][1] < _LEAD * ranked[1][1]:
        return None
    return ranked[0][0]


async def wrong_language(path: str | Path, magazine, config) -> str | None:
    """The file's language when it is clearly not the wanted one."""
    wanted = wanted_language(magazine, config)
    if wanted not in _WORDS:
        return None
    found = await asyncio.to_thread(detect_language, path)
    return found if found and found != wanted else None
