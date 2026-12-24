"""Extra queries needed by the « Synthèse » dashboard. None of them may make
the main query fail: whatever cannot be read is simply left out."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Optional

from ..core.models import COMMUNITY, OFFERING, STATUS_ERROR, STATUS_NOT_CONNECTED, PeriodConfig
from ..core.period_service import iso
from ..core.summary_service import checkable_days, headline_level, scopes_present
from .api_client import ApiClient, ApiError
from .progress import CancelCheck, ProgressCallback, ProgressEvent, never_cancelled, noop_progress
from .stats_service import PAGE_SIZE, fetch_many, fetch_stats

# Older than ROLLUP_AGE, so that the API answers with its daily rollups.
ROLLUP_LOOKBACK = timedelta(days=40)


@dataclass
class SummaryContext:
    references: list = field(default_factory=list)
    previous: dict = field(default_factory=dict)  # item_id -> (hits, bytes)
    rollups: dict = field(default_factory=dict)  # item_id -> {day: hits}


def _rollup(client: ApiClient, path: str, start: str, end: str, is_cancelled: CancelCheck) -> Optional[dict]:
    try:
        data, _, _ = client.get_json(
            path,
            (("start", start), ("end", end), ("details", "true"), ("page", "1"), ("limit", str(PAGE_SIZE))),
            is_cancelled=is_cancelled,
        )
    except ApiError:
        return None
    days: dict[str, int] = {}
    for row in data.get("details") or []:
        day = str(row.get("begin_date") or "")[:10]
        days[day] = days.get(day, 0) + int(row.get("hits") or 0)
    return days


def fetch_context(
    client: ApiClient,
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
    context.references = fetch_many(
        client, references, period.requested_start, period.requested_end, period.details_requested,
        progress_callback=progress_callback, is_cancelled=is_cancelled,
    )

    head = []
    for scope in scopes_present(results):
        scoped = [r for r in results if r.item.scope == scope]
        head += [r for r in scoped if r.item.kind == headline_level(scoped)]
    # A community total queried as a reference may become the headline figure.
    head += [r for r in context.references if r.item.kind == COMMUNITY]
    start, end = (iso(value) for value in previous_window)
    for index, result in enumerate(head, 1):
        if is_cancelled():
            return context
        progress_callback(ProgressEvent("stats_item", f"Période précédente {index}/{len(head)}", index, len(head)))
        before = fetch_stats(client, result.item, start, end, False, is_cancelled, now=now)
        if before.status not in (STATUS_ERROR, STATUS_NOT_CONNECTED):
            context.previous[result.item.item_id] = (before.hits, before.data_transfer)

    if period.details_requested and checkable_days(period.requested_start, period.requested_end, now):
        offerings = [r for r in results if r.item.kind == OFFERING and r.hits]
        for index, result in enumerate(offerings, 1):
            if is_cancelled():
                break
            progress_callback(ProgressEvent("stats_item", f"Contrôle de fiabilité {index}/{len(offerings)}", index, len(offerings)))
            days = _rollup(client, result.item.stats_path, iso(now - ROLLUP_LOOKBACK), period.requested_end, is_cancelled)
            if days is not None:
                context.rollups[result.item.item_id] = days
    return context
