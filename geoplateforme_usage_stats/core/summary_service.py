"""Data behind the « Synthèse » dashboard: calendar views (week, month,
quarter, year), headline figures, comparison with the previous period and the
daily reliability check. Pure Python, no Qt."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Optional

from .coverage_service import period_bucket
from .models import (
    ACCOUNT_KIND_LABELS,
    COMMUNITY,
    CONSUMER_PERMISSION,
    ENDPOINT,
    KEY_ACCESS,
    OFFERING,
    PRODUCER_PERMISSION,
    STATUS_ERROR,
    USER_KEY,
    USER_TOTAL,
    PeriodConfig,
)
from .period_service import parse_iso

VIEWS = (("week", "Semaine"), ("month", "Mois"), ("quarter", "Trimestre"), ("year", "Année"))
MONTHS = ("janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août",
          "septembre", "octobre", "novembre", "décembre")

# The most complete level present in a selection gives the headline figures:
# levels overlap, so they are never added together.
HEADLINE_PRIORITY = (COMMUNITY, ENDPOINT, OFFERING, PRODUCER_PERMISSION,
                     USER_TOTAL, CONSUMER_PERMISSION, USER_KEY, KEY_ACCESS)
LEVEL_LABELS = {
    OFFERING: "Offres", ENDPOINT: "Endpoints", PRODUCER_PERMISSION: "Permissions producteur",
    CONSUMER_PERMISSION: "Permissions consommateur", **ACCOUNT_KIND_LABELS,
}
SERVICE_LABELS = {
    "WMS-VECTOR": "WMS vecteur", "WFS": "WFS", "DOWNLOAD": "Téléchargement",
    "WMTS-TMS": "WMTS / TMS", "WMS-RASTER": "WMS raster",
}
ALL_SERVICES = "Tous services"
OTHER_SERVICES = "Autres"

# Beyond this age the API serves daily rollups instead of 5-minute data.
ROLLUP_AGE = timedelta(days=30)
FINE_DAYS = 29
RELIABILITY_TOLERANCE = 0.01
STRIP_DAYS = 31  # cells of the reliability strip, at most


def _midnight(value: datetime) -> datetime:
    return value.astimezone(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)


def _first_of_month(year: int, month: int) -> datetime:
    """``month`` may overflow either way (0 = December of the previous year)."""
    year += (month - 1) // 12
    return datetime(year, (month - 1) % 12 + 1, 1, tzinfo=timezone.utc)


def _bounds(view: str, offset: int, now: datetime) -> tuple[datetime, datetime]:
    """[start, next start) of the calendar period ``offset`` steps from the current one."""
    today = _midnight(now)
    if view == "week":
        start = today - timedelta(days=today.weekday()) + timedelta(weeks=offset)
        return start, start + timedelta(weeks=1)
    if view == "month":
        return _first_of_month(today.year, today.month + offset), _first_of_month(today.year, today.month + offset + 1)
    if view == "quarter":
        first = 3 * ((today.month - 1) // 3) + 1 + 3 * offset
        return _first_of_month(today.year, first), _first_of_month(today.year, first + 3)
    if view == "year":
        return _first_of_month(today.year + offset, 1), _first_of_month(today.year + offset + 1, 1)
    raise ValueError(f"Vue inconnue : {view}")


def view_range(view: str, offset: int, now: datetime) -> tuple[datetime, datetime]:
    start, following = _bounds(view, offset, now)
    return start, min(following - timedelta(milliseconds=1), now)


def view_label(view: str, offset: int, now: datetime) -> str:
    start, following = _bounds(view, offset, now)
    if view == "week":
        last = following - timedelta(days=1)
        label = f"Semaine {start.isocalendar()[1]} ({start:%d/%m} – {last:%d/%m/%Y})"
    elif view == "month":
        label = f"{MONTHS[start.month - 1].capitalize()} {start.year}"
    elif view == "quarter":
        label = f"T{(start.month - 1) // 3 + 1} {start.year}"
    else:
        label = str(start.year)
    return label + (" (à date)" if following > now else "")


def previous_range(start: datetime, end: datetime, view: Optional[str] = None,
                   offset: int = 0, now: Optional[datetime] = None) -> tuple[datetime, datetime]:
    """Same elapsed time in the previous period (calendar one when ``view`` is given)."""
    if view:
        previous_start, previous_next = _bounds(view, offset - 1, now or end)
        complete = end >= _bounds(view, offset, now or end)[1] - timedelta(seconds=1)
        previous_end = previous_next - timedelta(milliseconds=1)
        if not complete:
            previous_end = min(previous_start + (end - start), previous_end)
        return previous_start, previous_end
    return start - (end - start), start - timedelta(milliseconds=1)


def bucket_grain(view: Optional[str], duration_days: int) -> str:
    if view:
        return {"week": "day", "month": "day", "quarter": "week", "year": "month"}[view]
    if duration_days <= 31:
        return "day"
    return "week" if duration_days <= 120 else "month"


def headline_level(results: list) -> Optional[str]:
    kinds = {r.item.kind for r in results}
    return next((kind for kind in HEADLINE_PRIORITY if kind in kinds), None)


SCOPES = (("producer", "Mes données"), ("consumer", "Ma consommation"))


def scopes_present(results: list) -> list[str]:
    """Which of « my data » and « my consumption » the results cover: they
    answer different questions and are never mixed in one summary."""
    found = {r.item.scope for r in results}
    return [key for key, _ in SCOPES if key in found]


def headline_results(results: list, references: list, catalog_items: list) -> tuple[Optional[str], list]:
    """Level and results giving the headline figures. When every offering of the
    datastores looked at is selected, their community totals are used instead:
    a total is then preferred to a sum of offerings."""
    level = headline_level(results)
    if level == OFFERING:
        chosen = [r for r in results if r.item.kind == OFFERING]
        datastores = {r.item.datastore_id for r in chosen}
        every = {i.item_id for i in catalog_items if i.kind == OFFERING and i.datastore_id in datastores}
        communities = {r.item.datastore_id: r for r in references
                       if r.item.kind == COMMUNITY and r.status != STATUS_ERROR}
        if every <= {r.item.item_id for r in chosen} and datastores <= set(communities):
            return COMMUNITY, [communities[d] for d in sorted(datastores)]
    return level, [r for r in results if r.item.kind == level]


def reference_items(selected: list, catalog_items: list) -> list:
    """Community total and used endpoints of the datastores being looked at:
    the yardstick for the selection, queried in addition to it."""
    datastores = {i.datastore_id for i in selected if i.datastore_id}
    chosen = {i.item_id for i in selected}
    return [
        item for item in catalog_items
        if item.datastore_id in datastores and item.item_id not in chosen
        and (item.kind == COMMUNITY or (item.kind == ENDPOINT and item.endpoint_use > 0))
    ]


def checkable_days(start: str, end: str, now: datetime) -> list[str]:
    """Full days of the period for which both 5-minute data (less than 30 days
    old) and the daily rollup (about two days late) exist."""
    first, last = parse_iso(start), parse_iso(end)
    if first is None or last is None:
        return []
    day = _midnight(first)
    if day < first:
        day += timedelta(days=1)
    day = max(day, _midnight(now) - timedelta(days=FINE_DAYS))
    days = []
    while day + timedelta(days=1) <= last + timedelta(seconds=1) and day <= _midnight(now) - timedelta(days=2):
        days.append(day.date().isoformat())
        day += timedelta(days=1)
    return days


def strip_days(start: str, end: str) -> list[str]:
    """Every day the period touches, the latest ones when it is long."""
    first, last = parse_iso(start), parse_iso(end)
    if first is None or last is None:
        return []
    day, days = _midnight(first), []
    while day <= last:
        days.append(day.date().isoformat())
        day += timedelta(days=1)
    return days[-STRIP_DAYS:]


def _unchecked_reason(day: str, start: str, end: str, now: datetime) -> str:
    midnight = datetime.fromisoformat(day).replace(tzinfo=timezone.utc)
    if midnight > _midnight(now) - timedelta(days=2):
        return "Trop récent : la plateforme n'a pas fini de calculer le cumul journalier"
    if midnight < _midnight(now) - timedelta(days=FINE_DAYS):
        return "Plus de 30 jours : le détail de 5 minutes n'existe plus"
    return "Journée incomplète dans la période"


def reliability(results: list, rollups: dict, days: list[str], shown: Optional[list[str]] = None,
                reason=None) -> list[tuple[str, int, int, Optional[bool], str]]:
    """(day, hits from 5-minute data, hits in the daily rollup, consistent?, why
    not checked) for every day of ``shown``, summed over the offerings whose
    rollup could be read. Days outside ``days`` cannot be checked: ``None``."""
    shown = days if shown is None else shown
    if not days or not any(result.item.item_id in rollups for result in results):
        return []
    fine = dict.fromkeys(days, 0)
    rolled = dict.fromkeys(days, 0)
    for result in results:
        rollup = rollups.get(result.item.item_id)
        if rollup is None:
            continue
        for point in result.points:
            day = point.period_start[:10]
            if day in fine:
                fine[day] += point.hits
        for day, hits in rollup.items():
            if day in rolled:
                rolled[day] += hits
    return [
        (day, fine[day], rolled[day], abs(fine[day] - rolled[day]) <= fine[day] * RELIABILITY_TOLERANCE, "")
        if day in fine else (day, 0, 0, None, reason(day) if reason else "")
        for day in shown
    ]


@dataclass
class Summary:
    title: str = ""
    level: str = ""
    level_label: str = ""
    object_count: int = 0
    errors_count: int = 0
    hits: int = 0
    data_transfer: int = 0
    previous_hits: Optional[int] = None
    previous_data_transfer: Optional[int] = None
    comparison_note: str = ""
    average_hits: int = 0
    grain: str = "day"
    buckets: list = field(default_factory=list)
    series: list = field(default_factory=list)  # (service, hits per bucket, bytes per bucket)
    products: list = field(default_factory=list)  # (label, hits, bytes)
    share: Optional[float] = None
    share_label: str = ""
    reliability: list = field(default_factory=list)
    warning: str = ""


def _buckets(start: datetime, end: datetime, grain: str) -> list[str]:
    keys: dict[str, None] = {}
    day = _midnight(start)
    while day <= end:
        keys[period_bucket(day.strftime("%Y-%m-%dT00:00:00Z"), grain)] = None
        day += timedelta(days=1)
    return list(keys)


def _product_label(item, single_datastore: bool) -> str:
    name = item.label
    if single_datastore and item.datastore_name:
        name = name.removesuffix(f" · {item.datastore_name}")
    kind = SERVICE_LABELS.get(item.service_type, item.service_type)
    return f"{name} ({kind})" if kind else name


def _title(results: list) -> str:
    names = sorted({r.item.datastore_name for r in results if r.item.datastore_name})
    if not names:
        return "Ma consommation"
    return ", ".join(names) if len(names) <= 2 else f"{len(names)} entrepôts"


def build_summary(results: list, references: list, previous: dict, rollups: dict,
                  period: PeriodConfig, catalog_items: list, view: Optional[str] = None,
                  now: Optional[datetime] = None) -> Summary:
    now = now or datetime.now(timezone.utc)
    level, head = headline_results(results, references, catalog_items)
    if level is None:
        return Summary()
    start, end = parse_iso(period.requested_start), parse_iso(period.requested_end)
    grain = bucket_grain(view, period.duration_days)
    summary = Summary(
        title=_title(results), level=level, level_label=LEVEL_LABELS.get(level, level),
        object_count=len(head), errors_count=sum(1 for r in head if r.status == STATUS_ERROR),
        hits=sum(r.hits for r in head), data_transfer=sum(r.data_transfer for r in head),
        grain=grain,
    )
    summary.average_hits = round(summary.hits / max(1, period.duration_days))
    old = start is not None and now - start > ROLLUP_AGE

    if all(r.item.item_id in previous for r in head):
        if old and level not in (COMMUNITY, ENDPOINT, USER_TOTAL):
            summary.comparison_note = "comparaison non proposée au-delà de 30 jours à ce niveau"
        else:
            summary.previous_hits = sum(previous[r.item.item_id][0] for r in head)
            summary.previous_data_transfer = sum(previous[r.item.item_id][1] for r in head)

    everything = list(results) + list(references)
    split = head
    if level == COMMUNITY:
        datastores = {r.item.datastore_id for r in head}
        endpoints = [r for r in everything if r.item.kind == ENDPOINT and r.item.datastore_id in datastores]
        # Only a split that adds up to the headline is shown.
        if endpoints and abs(sum(r.hits for r in endpoints) - summary.hits) <= summary.hits * 0.02:
            split = endpoints

    summary.buckets = _buckets(start, end, grain) if start and end else []
    index = {key: i for i, key in enumerate(summary.buckets)}
    services: dict[str, list] = {}
    for result in split:
        kind = result.item.service_type
        name = SERVICE_LABELS.get(kind, OTHER_SERVICES) if kind else ALL_SERVICES
        hits, volume = services.setdefault(name, [[0] * len(index), [0] * len(index)])
        for point in result.points:
            position = index.get(period_bucket(point.period_start, grain))
            if position is not None:
                hits[position] += point.hits
                volume[position] += point.data_transfer
    summary.series = sorted(
        ((name, hits, volume) for name, (hits, volume) in services.items() if any(hits) or any(volume)),
        key=lambda row: -sum(row[1]),
    )

    offerings = [r for r in results if r.item.kind == OFFERING]
    shown = offerings or head
    single = len({r.item.datastore_id for r in shown}) == 1
    summary.products = sorted(
        ((_product_label(r.item, single), r.hits, r.data_transfer) for r in shown if r.hits or r.data_transfer),
        key=lambda row: -row[1],
    )

    communities = {r.item.datastore_id: r for r in everything
                   if r.item.kind == COMMUNITY and r.status != STATUS_ERROR}
    covered = [r for r in offerings if r.item.datastore_id in communities]
    if covered:
        datastores = {r.item.datastore_id for r in covered}
        total = sum(communities[d].hits for d in datastores)
        # Above 100 % the two sources disagree: nothing meaningful to show.
        if total and sum(r.hits for r in covered) <= total * 1.02:
            summary.share = sum(r.hits for r in covered) / total
            every = {i.item_id for i in catalog_items if i.kind == OFFERING and i.datastore_id in datastores}
            complete = every <= {r.item.item_id for r in covered}
            summary.share_label = "Rattaché à une offre" if complete else "Part de l'entrepôt couverte"

    if period.details_requested and rollups:
        days = checkable_days(period.requested_start, period.requested_end, now)
        summary.reliability = reliability(
            offerings, rollups, days, strip_days(period.requested_start, period.requested_end),
            lambda day: _unchecked_reason(day, period.requested_start, period.requested_end, now))
    checked = sum(1 for row in summary.reliability if row[3] is not None)
    bad = sum(1 for row in summary.reliability if row[3] is False)
    if bad:
        summary.warning = (f"Agrégats journaliers par offre différents des données de 5 minutes {bad} jour(s) sur "
                           f"{checked} vérifié(s). Les chiffres récents sont calculés à partir des "
                           "données de 5 minutes.")
    if old and level == COMMUNITY and offerings:
        summary.warning = (summary.warning + " " if summary.warning else "") + (
            "Au-delà de 30 jours, le détail par produit provient des agrégats journaliers ; les totaux sont ceux des services."
        )
    elif not bad and old and level in (OFFERING, PRODUCER_PERMISSION, CONSUMER_PERMISSION):
        summary.warning = ("Période de plus de 30 jours : les chiffres par offre proviennent des agrégats "
                           "journaliers. Pour un total, préférez les endpoints ou la communauté.")
    return summary
