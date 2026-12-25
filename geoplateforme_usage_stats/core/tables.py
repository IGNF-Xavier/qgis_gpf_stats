"""The tables the Processing algorithms exchange, and nothing else: their columns
and the conversion to and from the objects the window shows. The algorithms
and the window both go through these, so a column is defined once.

``columns`` are (name, "text" | "number") pairs; booleans are numbers (0/1).
Pure Python, no Qt: a missing value is ``None``."""
from __future__ import annotations

from dataclasses import fields
from typing import Iterable

from .models import (
    CatalogItem,
    DatastoreEndpointInfo,
    DatastoreInfo,
    DatastoreLoadError,
    DatastoreRef,
    PeriodConfig,
    StatsPoint,
    StatsResult,
    StorageUsage,
)

_ITEM_FIELDS = tuple(f.name for f in fields(CatalogItem))
_ITEM_NUMBERS = ("endpoint_use", "endpoint_quota")


def _columns(text: str = "", number: str = "") -> tuple:
    return tuple((name, "text") for name in text.split()) + tuple((name, "number") for name in number.split())


ITEM_COLUMNS = tuple((name, "number" if name in _ITEM_NUMBERS else "text") for name in _ITEM_FIELDS) + _columns(
    "scope item_id")
ERROR_COLUMNS = _columns("datastore_id datastore_name stage message")
RESULT_COLUMNS = ITEM_COLUMNS + _columns(
    "period_preset period_start period_end status message first_activity last_activity",
    "details_requested hits data_transfer http_status")
POINT_COLUMNS = _columns("item_id period_start period_end", "hits data_transfer")
SERIES_COLUMNS = _columns("item_id kind label datastore_name service_type period", "hits data_transfer")
DATASTORE_COLUMNS = _columns("datastore_id name technical_name community_id creation", "active")
STORAGE_COLUMNS = _columns("datastore_id role name type", "use_bytes quota_bytes")
SERVICE_COLUMNS = _columns("datastore_id name technical_name type urls", "open use quota")


def _text(value) -> str:
    return "" if value is None else str(value)


def _number(value) -> int:
    return 0 if value in (None, "") else int(value)


def _require(row: dict, names: tuple, source: str) -> None:
    missing = [name for name in names if not row.get(name)]
    if missing:
        raise ValueError(f"La table ne vient pas de « {source} » : colonne(s) absente(s) ou vide(s) : "
                         + ", ".join(missing))


# -- objects ------------------------------------------------------------------
def item_rows(items: Iterable[CatalogItem]) -> list[dict]:
    return [item.as_dict() for item in items]


def item_from_row(row: dict) -> CatalogItem:
    _require(row, ("kind", "label", "stats_path"), "Lister les objets interrogeables")
    return CatalogItem(**{
        name: _number(row.get(name)) if name in _ITEM_NUMBERS else _text(row.get(name)) for name in _ITEM_FIELDS
    })


def error_rows(errors: Iterable[DatastoreLoadError]) -> list[dict]:
    return [{"datastore_id": e.datastore_id, "datastore_name": e.datastore_name, "stage": e.stage,
             "message": e.message} for e in errors]


def errors_from_rows(rows: Iterable[dict]) -> list[DatastoreLoadError]:
    return [DatastoreLoadError(**{name: _text(row.get(name)) for name, _ in ERROR_COLUMNS}) for row in rows]


# -- results ------------------------------------------------------------------
def result_rows(results: Iterable[StatsResult], period: PeriodConfig) -> list[dict]:
    return [
        {
            **result.item.as_dict(),
            "period_preset": period.preset,
            "period_start": period.requested_start,
            "period_end": period.requested_end,
            "details_requested": int(period.details_requested),
            "status": result.status,
            "message": result.message,
            "first_activity": result.first_activity,
            "last_activity": result.last_activity,
            "hits": result.hits,
            "data_transfer": result.data_transfer,
            "http_status": result.http_status,
        }
        for result in results
    ]


def point_rows(results: Iterable[StatsResult]) -> list[dict]:
    return [
        {"item_id": result.item.item_id, "period_start": p.period_start, "period_end": p.period_end,
         "hits": p.hits, "data_transfer": p.data_transfer}
        for result in results for p in result.points
    ]


def results_from_rows(rows: Iterable[dict], points: Iterable[dict]) -> list[StatsResult]:
    by_item: dict[str, list] = {}
    for point in points:
        by_item.setdefault(_text(point.get("item_id")), []).append(StatsPoint(
            period_start=_text(point.get("period_start")), period_end=_text(point.get("period_end")),
            hits=_number(point.get("hits")), data_transfer=_number(point.get("data_transfer"))))
    results = []
    for row in rows:
        _require(row, ("status",), "Statistiques d'usage")
        item = item_from_row(row)
        status = row.get("http_status")
        results.append(StatsResult(
            item=item, http_status=None if status in (None, "") else int(status), status=_text(row.get("status")),
            hits=_number(row.get("hits")), data_transfer=_number(row.get("data_transfer")),
            points=by_item.get(item.item_id, []), first_activity=_text(row.get("first_activity")),
            last_activity=_text(row.get("last_activity")), message=_text(row.get("message"))))
    return results


# -- datastores ---------------------------------------------------------------
def datastore_rows(refs: Iterable[DatastoreRef], infos: Iterable[DatastoreInfo] = ()) -> list[dict]:
    details = {info.datastore_id: info for info in infos}
    rows = []
    for ref in refs:
        info = details.get(ref.datastore_id)
        rows.append({
            "datastore_id": ref.datastore_id,
            "name": info.name if info else ref.name,
            "technical_name": info.technical_name if info else ref.technical_name,
            "community_id": ref.community_id,
            "creation": info.creation if info else None,
            "active": int(info.active) if info else None,
        })
    return rows


def refs_from_rows(rows: Iterable[dict]) -> list[DatastoreRef]:
    return [DatastoreRef(datastore_id=_text(r.get("datastore_id")), name=_text(r.get("name")),
                         technical_name=_text(r.get("technical_name")), community_id=_text(r.get("community_id")))
            for r in rows]


def storage_rows(infos: Iterable[DatastoreInfo]) -> list[dict]:
    rows = []
    for info in infos:
        entries = [("data", s) for s in info.data_storages]
        entries += [(role, s) for role, s in (("uploads", info.uploads_storage), ("annexes", info.annexes_storage)) if s]
        rows.extend({"datastore_id": info.datastore_id, "role": role, "name": s.name, "type": s.type,
                     "use_bytes": s.use_bytes, "quota_bytes": s.quota_bytes} for role, s in entries)
    return rows


def service_rows(infos: Iterable[DatastoreInfo]) -> list[dict]:
    return [
        {"datastore_id": info.datastore_id, "name": e.name, "technical_name": e.technical_name, "type": e.type,
         "urls": " | ".join(e.urls), "open": int(e.open), "use": e.use, "quota": e.quota}
        for info in infos for e in info.endpoints
    ]


def infos_from_rows(datastores: Iterable[dict], storages: Iterable[dict], services: Iterable[dict]) -> list:
    """Only datastores whose detail was read (``active`` known)."""
    infos = {}
    for row in datastores:
        if row.get("active") is None:
            continue
        key = _text(row.get("datastore_id"))
        infos[key] = DatastoreInfo(
            datastore_id=key, name=_text(row.get("name")), technical_name=_text(row.get("technical_name")),
            active=bool(_number(row.get("active"))), creation=_text(row.get("creation")))
    for row in storages:
        info = infos.get(_text(row.get("datastore_id")))
        if info is None:
            continue
        usage = StorageUsage(name=_text(row.get("name")), type=_text(row.get("type")),
                             use_bytes=_number(row.get("use_bytes")), quota_bytes=_number(row.get("quota_bytes")))
        if row.get("role") == "uploads":
            info.uploads_storage = usage
        elif row.get("role") == "annexes":
            info.annexes_storage = usage
        else:
            info.data_storages.append(usage)
    for row in services:
        info = infos.get(_text(row.get("datastore_id")))
        if info is None:
            continue
        urls = tuple(u for u in _text(row.get("urls")).split(" | ") if u)
        info.endpoints.append(DatastoreEndpointInfo(
            name=_text(row.get("name")), technical_name=_text(row.get("technical_name")),
            type=_text(row.get("type")), open=bool(_number(row.get("open"))), use=_number(row.get("use")),
            quota=_number(row.get("quota")), urls=urls))
    return list(infos.values())
