from datetime import date, datetime, timezone

import pytest

from geoplateforme_usage_stats.core import automation, tables
from geoplateforme_usage_stats.core.models import (
    COMMUNITY, ENDPOINT, OFFERING, USER_TOTAL, CatalogItem, DatastoreEndpointInfo, DatastoreInfo,
    DatastoreLoadError, DatastoreRef, PeriodConfig, StatsPoint, StatsResult, StorageUsage,
)

NOW = datetime(2026, 12, 24, 9, 30, tzinfo=timezone.utc)
REFS = [DatastoreRef("id-a", "Entrepôt A", "tech-a", "com-a"), DatastoreRef("id-b", "Entrepôt B")]


def _day(value):
    return value.date().isoformat()


@pytest.mark.parametrize("key, first, last", [
    ("last_week", "2026-12-14", "2026-12-20"),
    ("last_month", "2026-11-01", "2026-11-30"),
    ("last_quarter", "2026-07-01", "2026-09-30"),
    ("last_year", "2025-01-01", "2025-12-31"),
    ("current_month", "2026-12-01", "2026-12-24"),
    ("last7", "2026-12-17", "2026-12-24"),
])
def test_relative_periods_are_computed_when_run(key, first, last):
    start, end = automation.period_range(key, NOW)
    assert (_day(start), _day(end)) == (first, last)


def test_chosen_dates_include_the_last_day_and_stop_now():
    start, end = automation.period_range("custom", NOW, date(2026, 12, 1), date(2026, 12, 31))
    assert start == datetime(2026, 12, 1, tzinfo=timezone.utc) and end == NOW
    with pytest.raises(ValueError):
        automation.period_range("custom", NOW, date(2026, 12, 1), None)
    with pytest.raises(ValueError):
        automation.period_range("custom", NOW, date(2026, 12, 2), date(2026, 12, 1))


def test_datastores_are_named_in_any_case_and_unknown_ones_are_refused():
    assert automation.match_datastores(REFS, "") == {"id-a", "id-b"}
    assert automation.match_datastores(REFS, "entrepôt a; ID-B") == {"id-a", "id-b"}
    assert automation.match_datastores(REFS, "tech-a") == {"id-a"}
    with pytest.raises(ValueError, match="Entrepôt A, Entrepôt B"):
        automation.match_datastores(REFS, "nulle part")


def test_datastore_choice_does_not_drop_the_consumption():
    items = [
        CatalogItem(OFFERING, "o", "/o", datastore_id="id-a", offering_id="o"),
        CatalogItem(OFFERING, "p", "/p", datastore_id="id-b", offering_id="p"),
        CatalogItem(ENDPOINT, "e", "/e", datastore_id="id-a", endpoint_id="e"),
        CatalogItem(USER_TOTAL, "me", "/me", object_id="me"),
    ]
    chosen = automation.select_items(items, {OFFERING, USER_TOTAL}, {"id-a"})
    assert [i.label for i in chosen] == ["o", "me"]


def test_results_survive_the_round_trip_through_tables():
    item = CatalogItem(ENDPOINT, "WFS", "/e", datastore_id="id-a", endpoint_id="e", endpoint_use=2, endpoint_quota=10)
    total = CatalogItem(COMMUNITY, "A", "/c", datastore_id="id-a", object_id="com-a")
    results = [
        StatsResult(item, 200, "with_usage", 7, 70, [StatsPoint("2026-12-14T00:00:00Z", "2026-12-14T23:00:00Z", 7, 70)],
                    "2026-12-14T00:00:00Z", "2026-12-14T23:00:00Z"),
        StatsResult(total, None, "error", message="panne"),
    ]
    period = PeriodConfig("last_week", "2026-12-14T00:00:00.000Z", "2026-12-20T23:59:59.999Z", 7, True, True, "day")
    rows = tables.result_rows(results, period)
    for columns, table in ((tables.RESULT_COLUMNS, rows), (tables.POINT_COLUMNS, tables.point_rows(results)),
                           (tables.ITEM_COLUMNS, tables.item_rows([item]))):
        assert all(set(row) == {name for name, _ in columns} for row in table)
    assert tables.results_from_rows(rows, tables.point_rows(results)) == results


def test_a_table_from_elsewhere_is_refused():
    with pytest.raises(ValueError, match="Lister les objets"):
        tables.item_from_row({"kind": "offering", "label": "x"})


def test_datastore_detail_survives_the_round_trip_through_tables():
    info = DatastoreInfo(
        "id-a", "Entrepôt A", "tech-a", False, "2025-01-02",
        data_storages=[StorageUsage("base", "POSTGRESQL", 5, 10)], annexes_storage=StorageUsage("S3", "S3", 1, 2),
        endpoints=[DatastoreEndpointInfo("WFS", "wfs", "WFS", False, 1, 5, ("https://a", "https://b"))])
    listed = tables.datastore_rows(REFS, [info])
    assert tables.refs_from_rows(listed) == REFS
    # "Entrepôt B" has no detail: it is listed but not rebuilt.
    assert tables.infos_from_rows(listed, tables.storage_rows([info]), tables.service_rows([info])) == [info]
    errors = [DatastoreLoadError("id-b", "Entrepôt B", "info", "délai dépassé")]
    assert tables.errors_from_rows(tables.error_rows(errors)) == errors


def test_series_adds_points_per_object_only():
    point = StatsPoint("2026-12-14T06:00:00Z", "2026-12-14T06:05:00Z", 2, 20)
    results = [StatsResult(CatalogItem(USER_TOTAL, "me", "/me", object_id=name), 200, "with_usage", 4, 40, [point, point])
               for name in ("a", "b")]
    rows = automation.series_rows(results, "day")
    assert [(r["item_id"], r["hits"], r["data_transfer"]) for r in rows] == [("user_total:a", 4, 40), ("user_total:b", 4, 40)]


def test_filled_days_replace_the_period():
    assert automation.effective_period("last_month", None, None) == "last_month"
    assert automation.effective_period("last_month", date(2026, 12, 1), date(2026, 12, 5)) == "custom"
    with pytest.raises(ValueError, match="premier et le dernier"):
        automation.period_range(automation.effective_period("last_month", date(2026, 12, 1), None), NOW,
                                date(2026, 12, 1), None)
