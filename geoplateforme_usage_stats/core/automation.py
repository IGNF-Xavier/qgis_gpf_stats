"""What the Processing algorithms need that the window gets from its widgets:
relative periods, levels, datastore names and the time series.
Pure Python, no Qt."""
from __future__ import annotations

from datetime import date, datetime, time, timezone
from typing import Iterable, Optional

from .coverage_service import period_bucket
from .models import (
    COMMUNITY,
    CONSUMER_PERMISSION,
    ENDPOINT,
    KEY_ACCESS,
    OFFERING,
    PRODUCER_PERMISSION,
    USER_KEY,
    USER_TOTAL,
    CatalogItem,
    DatastoreRef,
    StatsResult,
)
from .period_service import compute_preset_range
from .summary_service import view_range

# Order matters: a saved model stores the position in these lists.
PERIODS = (
    ("last_week", "Dernière semaine complète"),
    ("last_month", "Dernier mois complet"),
    ("last_quarter", "Dernier trimestre complet"),
    ("last_year", "Dernière année complète"),
    ("current_month", "Mois en cours"),
    ("last7", "7 derniers jours"),
    ("last30", "30 derniers jours"),
    ("custom", "Dates choisies"),
    ("current_week", "Semaine en cours"),
    ("current_quarter", "Trimestre en cours"),
    ("current_year", "Année en cours"),
    ("last12months", "12 derniers mois"),
)
# Periods that are a calendar view of the window: (view, offset).
CALENDAR = {
    "last_week": ("week", -1), "last_month": ("month", -1), "last_quarter": ("quarter", -1),
    "last_year": ("year", -1), "current_week": ("week", 0), "current_month": ("month", 0),
    "current_quarter": ("quarter", 0), "current_year": ("year", 0),
}
LEVELS = (
    (COMMUNITY, "Total de l'entrepôt"),
    (ENDPOINT, "Services (endpoints)"),
    (OFFERING, "Offres"),
    (PRODUCER_PERMISSION, "Permissions accordées (producteur)"),
    (USER_TOTAL, "Ma consommation (total)"),
    (USER_KEY, "Mes clés"),
    (KEY_ACCESS, "Accès de mes clés"),
    (CONSUMER_PERMISSION, "Permissions reçues (consommateur)"),
)
GRAINS = (("auto", "Automatique"), ("day", "Jour"), ("week", "Semaine"), ("month", "Mois"), ("raw", "Brut API"))
PRODUCER_LEVELS = frozenset({COMMUNITY, ENDPOINT, OFFERING, PRODUCER_PERMISSION})


def effective_period(key: str, first_day: Optional[date], last_day: Optional[date]) -> str:
    """Days that are filled in replace the period, whatever it says: typing
    other dates is enough to change them."""
    return "custom" if first_day or last_day else key


def period_range(key: str, now: datetime, first_day: Optional[date] = None,
                 last_day: Optional[date] = None) -> tuple[datetime, datetime]:
    """Start and end, in universal time, of one of the ``PERIODS``."""
    if key in CALENDAR:
        return view_range(*CALENDAR[key], now)
    if key in ("last7", "last30", "last12months"):
        return compute_preset_range(key, now)
    if key != "custom":
        raise ValueError(f"Période inconnue : {key}")
    if first_day is None or last_day is None:
        raise ValueError("Renseignez le premier et le dernier jour.")
    if last_day < first_day:
        raise ValueError("Le dernier jour précède le premier.")
    start = datetime.combine(first_day, time.min, tzinfo=timezone.utc)
    end = datetime.combine(last_day, time(23, 59, 59, 999000), tzinfo=timezone.utc)
    return start, min(end, now)


def match_datastores(refs: list[DatastoreRef], text: str) -> set:
    """Ids of the datastores named in ``text`` (names or ids separated by commas
    or semicolons, any case). Empty text means all of them."""
    wanted = [part.strip() for part in text.replace(";", ",").split(",") if part.strip()]
    if not wanted:
        return {ref.datastore_id for ref in refs}
    found: set = set()
    for name in wanted:
        matches = {ref.datastore_id for ref in refs
                   if name.casefold() in (ref.name.casefold(), ref.technical_name.casefold(), ref.datastore_id.casefold())}
        if not matches:
            available = ", ".join(sorted(ref.name for ref in refs)) or "aucun"
            raise ValueError(f"Entrepôt introuvable : « {name} ». Entrepôts accessibles : {available}.")
        found |= matches
    return found


def select_items(items: Iterable[CatalogItem], levels: Iterable[str], datastore_ids: set) -> list[CatalogItem]:
    """Items of the chosen levels; the datastore choice only applies to producer
    objects, since a consumption does not belong to one datastore."""
    levels = set(levels)
    return [
        item for item in items
        if item.kind in levels and (item.kind not in PRODUCER_LEVELS or item.datastore_id in datastore_ids)
    ]


def series_rows(results: Iterable[StatsResult], grain: str) -> list[dict]:
    """One row per object and per time step; nothing is added across objects."""
    rows = []
    for result in results:
        buckets: dict[str, list] = {}
        for point in result.points:
            key = period_bucket(point.period_start, grain)
            total = buckets.setdefault(key, [0, 0])
            total[0] += point.hits
            total[1] += point.data_transfer
        rows.extend(
            {
                "item_id": result.item.item_id, "kind": result.item.kind, "label": result.item.label,
                "datastore_name": result.item.datastore_name, "service_type": result.item.service_type,
                "period": key, "hits": hits, "data_transfer": volume,
            }
            for key, (hits, volume) in sorted(buckets.items())
        )
    return rows
