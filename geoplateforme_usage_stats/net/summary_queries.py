"""Extra queries needed by the « Synthèse » dashboard. None of them may make
the main query fail: whatever cannot be read is simply left out.

The queries themselves are made by ``query(items, start, end, details,
recompose)``: in the plugin, the « Statistiques d'usage » algorithm."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Callable, Optional

from ..core.models import COMMUNITY, OFFERING, STATUS_ERROR, STATUS_NOT_CONNECTED, PeriodConfig
from ..core.period_service import iso
from ..core.summary_service import checkable_days, headline_level, scopes_present
from .api_client import ApiClient
from .progress import CancelCheck, ProgressCallback, ProgressEvent, never_cancelled, noop_progress
from .stats_service import fetch_many

# Older than ROLLUP_AGE, so that the API answers with its daily rollups.
ROLLUP_LOOKBACK = timedelta(days=40)


@dataclass
class SummaryContext:
    references: list = field(default_factory=list)
    previous: dict = field(default_factory=dict)  # item_id -> (hits, bytes)
    rollups: dict = field(default_factory=dict)  # item_id -> {day: hits}


def direct_query(client: ApiClient, progress_callback: ProgressCallback = noop_progress,
                 is_cancelled: CancelCheck = never_cancelled, now: Optional[datetime] = None) -> Callable:
    def query(items, start, end, details, recompose=True):
        return fetch_many(client, items, start, end, details, progress_callback=progress_callback,
                          is_cancelled=is_cancelled, recompose=recompose, now=now)

    return query


def fetch_context(
    query: Callable,
    results: list,
    references: list,
    previous_window: tuple,
    period: PeriodConfig,
    progress_callback: ProgressCallback = noop_progress,
    is_cancelled: CancelCheck = never_cancelled,
    now: Optional[datetime] = None,
) -> SummaryContext:
    now = now or datetime.now(timezone.utc)
    context = SummaryContext()
    if references:
        context.references = query(references, period.requested_start, period.requested_end, period.details_requested)

    head = []
    for scope in scopes_present(results):
        scoped = [r for r in results if r.item.scope == scope]
        head += [r for r in scoped if r.item.kind == headline_level(scoped)]
    # A community total queried as a reference may become the headline figure.
    head += [r for r in context.references if r.item.kind == COMMUNITY]
    if head and not is_cancelled():
        progress_callback(ProgressEvent("stats_item", "Période précédente…"))
        start, end = (iso(value) for value in previous_window)
        for before in query([r.item for r in head], start, end, False):
            if before.status not in (STATUS_ERROR, STATUS_NOT_CONNECTED):
                context.previous[before.item.item_id] = (before.hits, before.data_transfer)

    offerings = [r.item for r in results if r.item.kind == OFFERING and r.hits]
    if offerings and not is_cancelled() and period.details_requested and checkable_days(
            period.requested_start, period.requested_end, now):
        progress_callback(ProgressEvent("stats_item", "Contrôle de fiabilité…"))
        rollups = query(offerings, iso(now - ROLLUP_LOOKBACK), period.requested_end, True, False)
        for rollup in rollups:
            if rollup.status in (STATUS_ERROR, STATUS_NOT_CONNECTED):
                continue
            days: dict[str, int] = {}
            for point in rollup.points:
                days[point.period_start[:10]] = days.get(point.period_start[:10], 0) + point.hits
            context.rollups[rollup.item.item_id] = days
    return context
