"""Fetch usage statistics for catalog items (Stats routes, section 1/10).

One item's failure never aborts the batch: a 404 becomes ``not_connected``
and any other failure becomes ``error`` on that item's :class:`StatsResult`,
while the rest of the selection keeps being processed.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Iterable, Optional

from ..core.period_service import iso, parse_iso
from ..core.models import CatalogItem, STATUS_ERROR, STATUS_NOT_CONNECTED, STATUS_WITH_USAGE, STATUS_WITHOUT_USAGE, StatsPoint, StatsResult
from .api_client import ApiClient, ApiError
from .progress import CancelCheck, ProgressCallback, ProgressEvent, never_cancelled, noop_progress

# A week of 5-minute detail is ~2000 points: at 50 per page that was 41
# requests per object. The API accepts much larger pages.
PAGE_SIZE = 1000
MAX_PAGES = 1000
# A period starting more than ~30 days ago is served from daily rollups, computed
# after the fact. It is queried in two parts so that everything still available
# at 5 minutes comes from that data.
ROLLUP_AGE = timedelta(days=30)
RECENT_TAIL = timedelta(days=29)


def _windows(requested_start: str, requested_end: str, now: Optional[datetime]) -> list[tuple[str, str]]:
    start, end = parse_iso(requested_start), parse_iso(requested_end)
    now = now or datetime.now(timezone.utc)
    if start is None or end is None or now - start <= ROLLUP_AGE:
        return [(requested_start, requested_end)]
    cut = (now - RECENT_TAIL).replace(hour=0, minute=0, second=0, microsecond=0)
    if end <= cut:
        return [(requested_start, requested_end)]
    return [(requested_start, iso(cut - timedelta(milliseconds=1))), (iso(cut), requested_end)]


def _by_day(points: list[StatsPoint]) -> list[StatsPoint]:
    """Same shape as the rollups, so a split period keeps one point per day."""
    days: dict[str, StatsPoint] = {}
    for point in points:
        key = point.period_start[:10]
        seen = days.get(key)
        days[key] = StatsPoint(
            period_start=seen.period_start if seen else point.period_start,
            period_end=point.period_end,
            hits=point.hits + (seen.hits if seen else 0),
            data_transfer=point.data_transfer + (seen.data_transfer if seen else 0),
        )
    return list(days.values())


def fetch_stats(
    client: ApiClient,
    item: CatalogItem,
    requested_start: str,
    requested_end: str,
    details_requested: bool,
    is_cancelled: CancelCheck = never_cancelled,
    now: Optional[datetime] = None,
    recompose: bool = True,
) -> StatsResult:
    """``recompose=False`` leaves an old period in one query, to read the daily
    rollups as the API serves them."""
    points: list[StatsPoint] = []
    totals: list[dict] = []
    http_status = None
    try:
        windows = _windows(requested_start, requested_end, now) if recompose else [(requested_start, requested_end)]
        for index, (start, end) in enumerate(windows):
            first_point = len(points)
            for page in range(1, MAX_PAGES + 1):
                data, _, http_status = client.get_json(
                    item.stats_path,
                    (
                        ("start", start),
                        ("end", end),
                        ("details", "true" if details_requested else "false"),
                        ("page", str(page)),
                        ("limit", str(PAGE_SIZE)),
                    ),
                    is_cancelled=is_cancelled,
                )
                if page == 1:
                    totals.append((data.get("total") or {}) if isinstance(data, dict) else {})
                current_details = data.get("details") or [] if isinstance(data, dict) else []
                points.extend(
                    StatsPoint(
                        period_start=str(row.get("begin_date") or ""),
                        period_end=str(row.get("end_date") or ""),
                        hits=int(row.get("hits") or 0),
                        data_transfer=int(row.get("data_transfer") or 0),
                    )
                    for row in current_details
                )
                if not details_requested or len(current_details) < PAGE_SIZE:
                    break
            else:
                return StatsResult(item=item, http_status=None, status=STATUS_ERROR, message="Pagination interrompue sans réponse finale.")
            if index:  # the recent part of a split period
                points[first_point:] = _by_day(points[first_point:])
    except ApiError as exc:
        status = STATUS_NOT_CONNECTED if exc.status == 404 else STATUS_ERROR
        return StatsResult(item=item, http_status=exc.status, status=status, message=exc.message)
    hits = sum(int(t.get("hits") or 0) for t in totals)
    data_transfer = sum(int(t.get("data_transfer") or 0) for t in totals)
    return StatsResult(
        item=item,
        http_status=http_status,
        status=STATUS_WITH_USAGE if (hits or data_transfer) else STATUS_WITHOUT_USAGE,
        hits=hits,
        data_transfer=data_transfer,
        points=points,
        first_activity=min((str(t["begin_date"]) for t in totals if t.get("begin_date")), default=""),
        last_activity=max((str(t["end_date"]) for t in totals if t.get("end_date")), default=""),
    )


def fetch_many(
    client: ApiClient,
    items: Iterable[CatalogItem],
    requested_start: str,
    requested_end: str,
    details_requested: bool,
    progress_callback: ProgressCallback = noop_progress,
    is_cancelled: CancelCheck = never_cancelled,
    recompose: bool = True,
    now: Optional[datetime] = None,
) -> list[StatsResult]:
    items = list(items)
    results = []
    for index, item in enumerate(items, 1):
        if is_cancelled():
            break
        progress_callback(
            ProgressEvent("stats_item", f"{index}/{len(items)} · {item.label}", current=index, total=len(items))
        )
        results.append(fetch_stats(
            client, item, requested_start, requested_end, details_requested, is_cancelled,
            now=now, recompose=recompose))
    return results
