"""Publication frequency names.

The calendar only schedules the canonical names. Metadata sources and users also write French
words and abbreviations ("Hebd."), for which no issue was ever created.
"""

import logging

logger = logging.getLogger(__name__)

_ALIASES = {
    "daily": ("quotidien", "quotidienne", "quot"),
    "weekly": ("hebdomadaire", "hebdo", "hebd"),
    "biweekly": ("bi-weekly", "fortnightly", "bimensuel", "bimensuelle"),
    "monthly": ("mensuel", "mensuelle", "mens"),
    "bimonthly": ("bi-monthly", "bimestriel", "bimestrielle", "bimestr"),
    "quarterly": ("trimestriel", "trimestrielle", "trim"),
    "semiannual": ("semi-annual", "semestriel", "semestrielle", "semestr"),
    "annual": ("yearly", "annuel", "annuelle"),
    "irregular": ("irrégulier", "irreg"),
}
_CANONICAL = {alias: name for name, aliases in _ALIASES.items() for alias in (name, *aliases)}


def normalize_frequency(raw: str | None) -> str | None:
    """Return the canonical name, or ``raw`` unchanged (with a warning) when unknown."""
    if not raw:
        return raw
    # "Trimestriel : 4 n° + 1 supplément", "Hebd."
    key = raw.split(":", 1)[0].strip().rstrip(".").strip().lower()
    name = _CANONICAL.get(key)
    if name is None:
        logger.warning("Unknown frequency %r: no issues will be scheduled for it", raw)
        return raw
    return name
