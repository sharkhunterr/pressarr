"""Calendar and forecast service."""
import json
import logging
from datetime import date, timedelta

from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.issue import Issue
from app.models.magazine import Magazine

logger = logging.getLogger(__name__)


def _resolve_issue_groups(magazine: Magazine) -> list[set[int]]:
    """Retourne la liste des groupes de jours coalescés pour ce magazine.

    Priorité :
      1. `magazine.issue_groups` (JSON `[{days: [int], label?: str}]`)
         → liste de sets
      2. Fallback `magazine.weekend_days` (CSV historique) → 1 groupe
      3. Ni l'un ni l'autre → liste vide (pas de coalescing)

    Best-effort : JSON mal formé = fallback silencieux.
    """
    raw = getattr(magazine, "issue_groups", None)
    if raw:
        try:
            data = json.loads(raw)
            if isinstance(data, list):
                out: list[set[int]] = []
                for g in data:
                    if isinstance(g, dict):
                        days = g.get("days") or []
                    elif isinstance(g, list):
                        days = g
                    else:
                        continue
                    s = {int(d) for d in days if 0 <= int(d) <= 6}
                    if s:
                        out.append(s)
                if out:
                    return out
        except Exception:  # noqa: BLE001
            logger.debug("issue_groups JSON parse failed for mag %s",
                         magazine.id, exc_info=True)
    # Fallback CSV legacy weekend_days → 1 groupe unique
    wd_raw = getattr(magazine, "weekend_days", None)
    if wd_raw:
        s = {int(d) for d in wd_raw.split(",") if d.strip()}
        if s:
            return [s]
    return []


def _add_months(d: date, months: int) -> date:
    """Add *months* calendar months to a date, clamping to valid day."""
    month = d.month - 1 + months
    year = d.year + month // 12
    month = month % 12 + 1
    import calendar as _cal
    day = min(d.day, _cal.monthrange(year, month)[1])
    return date(year, month, day)


# Frequency to callable: each returns a new date given a starting date
FREQUENCY_DELTAS: dict[str, timedelta | int] = {
    "daily": timedelta(days=1),
    "weekly": timedelta(weeks=1),
    "biweekly": timedelta(weeks=2),
    "monthly": 1,       # months
    "bimonthly": 2,     # months
    "quarterly": 3,     # months
    "semiannual": 6,    # months
    "annual": 12,       # months
}


def _advance_date(d: date, frequency: str) -> date:
    """Advance a date by one period of the given frequency."""
    delta = FREQUENCY_DELTAS[frequency]
    if isinstance(delta, timedelta):
        return d + delta
    # delta is an int representing months
    return _add_months(d, delta)


async def get_calendar(
    db: AsyncSession,
    start: date,
    end: date,
    magazine_id: int | None = None,
    include_forecast: bool = True,
) -> list[dict]:
    """Get calendar entries (real issues + forecasts) within date range."""
    query = select(Issue).join(Magazine)

    filters = [
        Issue.publication_date >= start,
        Issue.publication_date <= end,
    ]

    if magazine_id is not None:
        filters.append(Issue.magazine_id == magazine_id)

    if not include_forecast:
        filters.append(Issue.is_forecast == False)  # noqa: E712

    query = query.where(and_(*filters)).order_by(Issue.publication_date)

    result = await db.execute(query)
    issues = result.scalars().all()

    entries = []
    for issue in issues:
        # Load the magazine title
        mag_result = await db.execute(
            select(Magazine).where(Magazine.id == issue.magazine_id)
        )
        mag = mag_result.scalars().first()

        entries.append({
            "issue_id": issue.id if not issue.is_forecast else None,
            "magazine_id": issue.magazine_id,
            "magazine_title": mag.title if mag else "Unknown",
            "cover_url": f"/api/v1/issue/{issue.id}/cover" if issue.cover_path else None,
            "date": issue.publication_date,
            "number": issue.number,
            "status": issue.status,
            "is_forecast": issue.is_forecast,
        })
    return entries


async def generate_forecasts(
    db: AsyncSession,
    magazine: Magazine,
    months_ahead: int = 6,
) -> list[Issue]:
    """Generate forecast issues for a magazine based on its frequency."""
    if magazine.frequency == "irregular" or magazine.frequency not in FREQUENCY_DELTAS:
        return []

    # Parse excluded weekdays (ISO: 0=Monday … 6=Sunday)
    excluded: set[int] = set()
    if magazine.excluded_days:
        excluded = {int(d) for d in magazine.excluded_days.split(",") if d.strip()}

    today = date.today()
    end_date = _add_months(today, months_ahead)

    # Determine the earliest date we should generate forecasts for
    start_date = today
    monitoring_start = getattr(magazine, "monitoring_start_date", None)
    if monitoring_start:
        if isinstance(monitoring_start, str):
            monitoring_start = date.fromisoformat(monitoring_start)
        if monitoring_start > start_date:
            start_date = monitoring_start

    # Find the last known issue date
    result = await db.execute(
        select(Issue)
        .where(
            Issue.magazine_id == magazine.id,
            Issue.is_forecast == False,  # noqa: E712
        )
        .order_by(Issue.publication_date.desc().nullslast())
        .limit(1)
    )
    last_issue = result.scalars().first()

    if last_issue and last_issue.publication_date:
        next_date = _advance_date(last_issue.publication_date, magazine.frequency)
    else:
        # No known issues, start from today
        next_date = start_date

    # Snap to configured release_weekday for weekly / biweekly. This
    # makes the forecast align to the correct day of the week even
    # when the seed date (monitoring_start_date or last real issue)
    # is on a different day. E.g. Paris Match released Thursday :
    # `release_weekday=3` guarantees every forecast is a Thursday
    # regardless of when the operator added the magazine.
    weekly_freqs = ("weekly", "biweekly")
    rwd = getattr(magazine, "release_weekday", None)
    if rwd is not None and magazine.frequency in weekly_freqs:
        rwd = int(rwd) % 7
        # Advance next_date forward to the next matching weekday
        # (keeps at or after next_date, never rewinds).
        delta_days = (rwd - next_date.weekday()) % 7
        next_date = next_date + timedelta(days=delta_days)

    # Find issue with highest number (for auto-increment)
    last_numbered_result = await db.execute(
        select(Issue)
        .where(
            Issue.magazine_id == magazine.id,
            Issue.is_forecast == False,  # noqa: E712
            Issue.number.isnot(None),
        )
        .order_by(Issue.number.desc())
        .limit(1)
    )
    last_numbered_issue = last_numbered_result.scalars().first()
    last_number = last_numbered_issue.number if last_numbered_issue else None

    # Remove existing forecasts for this magazine — but KEEP forecasts that
    # have been promoted to "wanted" or grabbed ("snatched"), as those are
    # actively tracked for download.
    existing_forecasts = await db.execute(
        select(Issue).where(
            Issue.magazine_id == magazine.id,
            Issue.is_forecast == True,  # noqa: E712
            Issue.status.in_(["upcoming", "delayed", "skipped"]),
        )
    )
    for forecast in existing_forecasts.scalars().all():
        await db.delete(forecast)
    await db.flush()

    # Collect existing real issue numbers to avoid unique constraint violations
    existing_numbers_result = await db.execute(
        select(Issue.number).where(
            Issue.magazine_id == magazine.id,
            Issue.is_forecast == False,  # noqa: E712
            Issue.number.isnot(None),
        )
    )
    existing_numbers: set[int] = {row[0] for row in existing_numbers_result.all()}

    # Estimate the starting number accounting for date gaps
    last_numbered_date = last_numbered_issue.publication_date if last_numbered_issue else None
    if last_number is not None and last_numbered_date:
        # Count how many periods fit between last numbered issue and the first forecast date
        cursor = last_numbered_date
        periods_skipped = 0
        while _advance_date(cursor, magazine.frequency) < max(next_date, start_date):
            cursor = _advance_date(cursor, magazine.frequency)
            if cursor.weekday() not in excluded:
                periods_skipped += 1
        number = last_number + periods_skipped + 1
    elif last_number is not None:
        number = last_number + 1
    else:
        number = None

    # Generate new forecasts
    created = []

    # Parse issue_groups (JSON multi-groupes) avec fallback weekend_days.
    # Chaque groupe = set de weekdays coalescés en 1 issue. Ex:
    #   [{days:[6,0]}, {days:[5]}] pour Le Monde : (dim+lun) combinés
    #   dans 1 issue, sam en issue séparée.
    issue_groups_list = _resolve_issue_groups(magazine)
    # Set flat de tous les jours couverts par au moins un groupe —
    # sert au check « ce jour appartient-il à un groupe ? » (0(1)).
    groups_flat: set[int] = set().union(*issue_groups_list) if issue_groups_list else set()

    def _group_of(wd: int) -> set[int] | None:
        """Retourne le set du groupe auquel appartient wd, ou None."""
        for g in issue_groups_list:
            if wd in g:
                return g
        return None

    def _emit_forecast(pub_date: date, next_number: int | None) -> int | None:
        """Crée un forecast pour pub_date, retourne le prochain numéro."""
        num = next_number
        if num is not None:
            while num in existing_numbers:
                num += 1
        forecast = Issue(
            magazine_id=magazine.id,
            number=num,
            publication_date=pub_date,
            year=pub_date.year,
            month=pub_date.month,
            day=pub_date.day,
            status="upcoming",
            monitored=magazine.monitored,
            is_forecast=True,
        )
        db.add(forecast)
        created.append(forecast)
        return (num + 1) if num is not None else None

    if magazine.frequency == "daily" and groups_flat:
        # Iteration day-by-day avec coalescing par groupe. Un buffer
        # accumule les jours consécutifs qui appartiennent au MÊME
        # groupe ; on émet sur le dernier jour du groupe dès qu'on
        # sort du groupe (jour excluded, jour non-groupé, ou changement
        # de groupe entre 2 jours consécutifs).
        buf: list[date] = []
        buf_group: set[int] | None = None
        cur = next_date
        while cur <= end_date:
            if cur >= start_date:
                wd = cur.weekday()
                if wd in excluded:
                    if buf:
                        number = _emit_forecast(buf[-1], number)
                        buf, buf_group = [], None
                else:
                    g = _group_of(wd)
                    if g is not None:
                        if buf_group is not None and g is not buf_group:
                            # Changement de groupe → flush le précédent
                            number = _emit_forecast(buf[-1], number)
                            buf = []
                        buf.append(cur)
                        buf_group = g
                    else:
                        # Jour normal (pas dans un groupe) → flush et émet
                        if buf:
                            number = _emit_forecast(buf[-1], number)
                            buf, buf_group = [], None
                        number = _emit_forecast(cur, number)
            cur = cur + timedelta(days=1)
        if buf:
            number = _emit_forecast(buf[-1], number)
    else:
        # Autres fréquences (weekly/monthly/…) : pas de coalescing,
        # comportement historique inchangé.
        while next_date <= end_date:
            if next_date >= start_date and next_date.weekday() not in excluded:
                number = _emit_forecast(next_date, number)
            next_date = _advance_date(next_date, magazine.frequency)

    await db.flush()
    return created


async def generate_backlog_wanted(
    db: AsyncSession,
    magazine: Magazine,
    up_to: date | None = None,
) -> list[Issue]:
    """Génère les issues WANTED entre monitoring_start_date et today.

    Distinct de `generate_forecasts` qui génère les issues FUTURES en
    statut `upcoming`. Ici on remplit le backlog : toutes les issues
    qui auraient dû sortir depuis le début du monitoring jusqu'à
    maintenant, marquées directement en `wanted` prêtes pour recherche.

    Respecte :
      - ``excluded_days`` : jour skippé (pas d'édition ce jour)
      - ``weekend_days`` : jours regroupés en 1 seule issue combinée
        (émise avec publication_date = dernier jour du groupe)
      - Duplicates : skip si une issue existe déjà pour cette date

    Cas d'usage : user ajoute Le Monde le 30/08 avec
    monitoring_start_date=24/08 → génère issues wanted 24, 25, 26,
    27, 28, 29, 30/08 (moins les excluded, moins les weekend_days
    coalescés en 1 issue).
    """
    if not magazine.monitored:
        return []
    freq = getattr(magazine, "frequency", None)
    if freq == "irregular" or freq not in FREQUENCY_DELTAS:
        return []
    start = magazine.monitoring_start_date
    if not start:
        return []
    if isinstance(start, str):
        start = date.fromisoformat(start)
    end = up_to or date.today()
    if start > end:
        return []

    excluded: set[int] = set()
    if magazine.excluded_days:
        excluded = {
            int(d) for d in magazine.excluded_days.split(",") if d.strip()
        }
    # Multi-groupes : voir _resolve_issue_groups.
    issue_groups_list = _resolve_issue_groups(magazine)
    groups_flat: set[int] = set().union(*issue_groups_list) if issue_groups_list else set()

    def _group_of(wd: int) -> set[int] | None:
        for g in issue_groups_list:
            if wd in g:
                return g
        return None

    # Nettoie les FORECASTS non-actionnés qui tombent dans la fenêtre
    # [start, end] — ceux-là sont techniquement du BACKLOG, pas du
    # future : ils vont être remplacés par des `wanted` immédiatement.
    # On préserve les forecasts déjà promus (wanted/snatched) ainsi
    # que les issues non-forecast (vraies issues importées).
    stale_forecasts = await db.execute(
        select(Issue).where(
            Issue.magazine_id == magazine.id,
            Issue.is_forecast == True,  # noqa: E712
            Issue.status.in_(["upcoming", "delayed", "skipped"]),
            Issue.publication_date >= start,
            Issue.publication_date <= end,
        )
    )
    for stale in stale_forecasts.scalars().all():
        await db.delete(stale)
    await db.flush()

    # Dates déjà présentes après nettoyage → skip pour éviter doublons.
    existing_res = await db.execute(
        select(Issue.publication_date).where(
            Issue.magazine_id == magazine.id,
            Issue.publication_date.isnot(None),
        )
    )
    existing_dates: set[date] = {r[0] for r in existing_res.all() if r[0]}

    created: list[Issue] = []

    def _emit(pub_date: date) -> None:
        if pub_date in existing_dates:
            return
        issue = Issue(
            magazine_id=magazine.id,
            publication_date=pub_date,
            year=pub_date.year,
            month=pub_date.month,
            day=pub_date.day,
            status="wanted",
            monitored=magazine.monitored,
            is_forecast=False,
        )
        db.add(issue)
        created.append(issue)
        existing_dates.add(pub_date)

    if freq == "daily":
        # Iteration day-by-day, avec coalescing multi-groupes des
        # jours consécutifs en 1 issue. Un buffer accumule tant qu'on
        # reste dans le MÊME groupe ; changement de groupe / jour non-
        # groupé / jour excluded → flush le buffer sur son dernier jour.
        cur = start
        buf: list[date] = []
        buf_group: set[int] | None = None
        while cur <= end:
            wd = cur.weekday()
            if wd in excluded:
                if buf:
                    _emit(buf[-1])
                    buf, buf_group = [], None
            else:
                g = _group_of(wd)
                if g is not None:
                    if buf_group is not None and g is not buf_group:
                        _emit(buf[-1])
                        buf = []
                    buf.append(cur)
                    buf_group = g
                else:
                    if buf:
                        _emit(buf[-1])
                        buf, buf_group = [], None
                    _emit(cur)
            cur = cur + timedelta(days=1)
        if buf:
            _emit(buf[-1])
    else:
        # Fréquence period-based : une issue par tick, pas de weekend
        # coalescing (concept ne s'applique pas au monthly+).
        cur = start
        while cur <= end:
            if cur.weekday() not in excluded:
                _emit(cur)
            cur = _advance_date(cur, freq)

    await db.flush()
    return created


async def reconcile_forecast(
    db: AsyncSession,
    issue: Issue,
    window_days: int | None = None,
) -> bool:
    """Replace a matching forecast when a real issue is imported.

    The window is frequency-aware: daily/weekly use 7 days,
    monthly+ uses the full month to avoid mismatches when the
    parsed day differs from the forecast day.
    """
    if not issue.publication_date:
        return False

    # Determine window based on magazine frequency
    if window_days is None:
        mag_result = await db.execute(
            select(Magazine).where(Magazine.id == issue.magazine_id)
        )
        mag = mag_result.scalars().first()
        freq = mag.frequency if mag else "monthly"
        if freq == "daily":
            window_days = 0  # the neighbouring days are other issues
        elif freq in ("weekly", "biweekly"):
            window_days = 7
        elif freq in ("quarterly", "semiannual", "annual"):
            window_days = 95  # ~3 months
        else:
            window_days = 32  # monthly/bimonthly

    window_start = issue.publication_date - timedelta(days=window_days)
    window_end = issue.publication_date + timedelta(days=window_days)

    result = await db.execute(
        select(Issue).where(
            Issue.magazine_id == issue.magazine_id,
            Issue.id != issue.id,
            Issue.is_forecast == True,  # noqa: E712
            Issue.publication_date >= window_start,
            Issue.publication_date <= window_end,
        ).limit(1)
    )
    forecast = result.scalars().first()

    if forecast:
        await db.delete(forecast)
        await db.flush()
        return True
    return False


# Magazines reach Usenet and newsstands before their cover date (UK Jan 2027
# was posted on 22 Dec), so a monthly-or-slower title is searched this many
# days ahead of its forecast date. Daily/weekly titles are not.
_PROMOTE_LEAD_DAYS = {
    "monthly": 35, "mensuel": 35,
    "bimonthly": 65, "bi-monthly": 65, "bimestriel": 65,
    "quarterly": 95, "trimestriel": 95,
}


async def promote_due_forecasts(db: AsyncSession) -> int:
    """Promote forecast issues from 'upcoming' to 'wanted' when their
    publication_date has arrived (publication_date <= today), or is within
    the frequency's lead time for monthly-or-slower magazines.

    Only promotes forecasts that are monitored and still 'upcoming'.
    Does NOT touch 'skipped' or 'delayed' forecasts.
    """
    today = date.today()
    result = await db.execute(
        select(Issue, Magazine.frequency)
        .join(Magazine, Magazine.id == Issue.magazine_id)
        .where(
            Issue.is_forecast == True,  # noqa: E712
            Issue.status == "upcoming",
            Issue.monitored == True,  # noqa: E712
            Issue.publication_date <= today + timedelta(days=95),
        )
    )
    forecasts = [
        issue for issue, freq in result.all()
        if issue.publication_date is not None
        and issue.publication_date
        <= today + timedelta(days=_PROMOTE_LEAD_DAYS.get((freq or "").strip().lower(), 0))
    ]
    count = 0
    promoted_ids: list[int] = []
    for forecast in forecasts:
        forecast.status = "wanted"
        forecast.is_forecast = False
        promoted_ids.append(forecast.id)
        count += 1
    if count:
        await db.flush()
        logger.info("Promoted %d due forecasts to wanted", count)
        # Auto-trigger recherche pour chaque forecast promoted. Le
        # scheduler rss_sync tourne toutes les 30 min mais l'utilisateur
        # veut un feedback immédiat : le pipeline complet tourne en
        # background dès la promotion, résultat visible en /activity.
        from app.services.wanted_search_service import (
            trigger_wanted_search_in_background,
        )
        for iid in promoted_ids:
            trigger_wanted_search_in_background(iid)
    return count


async def mark_delayed_forecasts(db: AsyncSession) -> int:
    """Mark forecasts that are more than 7 days past their date as delayed."""
    cutoff = date.today() - timedelta(days=7)
    result = await db.execute(
        select(Issue).where(
            Issue.is_forecast == True,  # noqa: E712
            Issue.publication_date < cutoff,
            Issue.status.in_(["upcoming", "wanted"]),
        )
    )
    forecasts = result.scalars().all()
    count = 0
    for forecast in forecasts:
        forecast.status = "delayed"
        count += 1
    if count:
        await db.flush()
    return count


async def skip_forecast(db: AsyncSession, issue_id: int) -> Issue | None:
    """Skip a forecast issue."""
    result = await db.execute(
        select(Issue).where(Issue.id == issue_id, Issue.is_forecast == True)  # noqa: E712
    )
    issue = result.scalars().first()
    if not issue:
        return None
    issue.status = "skipped"
    await db.flush()
    return issue


async def unskip_forecast(db: AsyncSession, issue_id: int) -> Issue | None:
    """Unskip a forecast issue."""
    result = await db.execute(
        select(Issue).where(
            Issue.id == issue_id,
            Issue.is_forecast == True,  # noqa: E712
            Issue.status == "skipped",
        )
    )
    issue = result.scalars().first()
    if not issue:
        return None
    issue.status = "upcoming"
    await db.flush()
    return issue
