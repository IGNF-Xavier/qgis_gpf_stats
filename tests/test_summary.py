from datetime import datetime, timezone

from geoplateforme_usage_stats.core import summary_service as ss
from geoplateforme_usage_stats.core.formatting import fr_bytes, fr_change, fr_compact
from geoplateforme_usage_stats.core.models import (
    COMMUNITY, ENDPOINT, OFFERING, CatalogItem, PeriodConfig, StatsPoint, StatsResult,
)

NOW = datetime(2026, 12, 24, 9, tzinfo=timezone.utc)


def _utc(*args):
    return datetime(*args, tzinfo=timezone.utc)


def test_calendar_views():
    assert ss.view_range("week", -1, NOW)[0] == _utc(2026, 12, 14)
    assert ss.view_range("month", -1, NOW) == (_utc(2026, 11, 1), _utc(2026, 11, 30, 23, 59, 59, 999000))
    assert ss.view_range("quarter", -1, NOW)[0] == _utc(2026, 7, 1)
    assert ss.view_range("year", -1, NOW)[0] == _utc(2025, 1, 1)
    assert ss.view_range("month", 0, NOW) == (_utc(2026, 12, 1), NOW)
    assert ss.view_range("month", -12, NOW)[0] == _utc(2025, 12, 1)
    assert ss.view_label("quarter", 0, NOW) == "T4 2026 (à date)"
    assert ss.view_label("month", -1, NOW) == "Novembre 2026"


def test_previous_period_is_the_previous_calendar_one_or_the_same_elapsed_time():
    start, end = ss.view_range("month", -1, NOW)
    assert ss.previous_range(start, end, "month", -1, NOW) == (_utc(2026, 10, 1), _utc(2026, 10, 31, 23, 59, 59, 999000))
    start, end = ss.view_range("month", 0, NOW)
    assert ss.previous_range(start, end, "month", 0, NOW) == (_utc(2026, 11, 1), _utc(2026, 11, 24, 9))


def test_checkable_days_exclude_old_partial_and_late_days():
    days = ss.checkable_days("2026-10-01T00:00:00.000Z", "2026-12-24T09:00:00.000Z", NOW)
    assert days[0] == "2026-11-25" and days[-1] == "2026-12-22"
    assert ss.checkable_days("2026-10-01T00:00:00.000Z", "2026-10-31T00:00:00.000Z", NOW) == []


def _result(kind, object_id, hits, points=(), service="", endpoint_use=0):
    item = CatalogItem(
        kind=kind, label=object_id, stats_path=f"/{object_id}", datastore_id="ds", datastore_name="Entrepôt démo",
        service_type=service, object_id=object_id, endpoint_id=object_id, offering_id=object_id, endpoint_use=endpoint_use,
    )
    rows = [StatsPoint(f"{day}T00:00:00.000Z", "", value, value * 10) for day, value in points]
    return StatsResult(item=item, http_status=200, status="with_usage", hits=hits, data_transfer=hits * 10, points=rows)


def test_summary_headline_split_share_and_reliability():
    points = [("2026-12-20", 40), ("2026-12-21", 60)]
    community = _result(COMMUNITY, "com", 100)
    endpoint = _result(ENDPOINT, "ep", 100, points, "WFS", 1)
    offering = _result(OFFERING, "off", 99, [("2026-12-20", 40), ("2026-12-21", 59)], "WFS")
    period = PeriodConfig("custom", "2026-12-20T00:00:00.000Z", "2026-12-21T23:59:59.999Z", 2, True, True, "day")

    summary = ss.build_summary(
        [community, offering], [endpoint], {community.item.item_id: (200, 0)},
        {offering.item.item_id: {"2026-12-20": 40, "2026-12-21": 3}}, period, [offering.item], now=NOW,
    )

    assert summary.level == COMMUNITY and summary.hits == 100 and summary.previous_hits == 200
    assert [(name, hits) for name, hits, _ in summary.series] == [("WFS", [40, 60])]
    assert summary.share == 0.99 and summary.share_label == "Rattaché à une offre"
    assert [row[3] for row in summary.reliability] == [True, False]
    assert "1 jour(s) sur 2" in summary.warning


def test_every_day_of_the_week_has_its_cell_even_when_it_cannot_be_checked():
    offering = _result(OFFERING, "off", 5, [("2026-12-18", 5)])
    period = PeriodConfig("custom", "2026-12-17T00:00:00.000Z", "2026-12-23T23:59:59.999Z", 7, True, True, "day")
    summary = ss.build_summary([offering], [], {}, {offering.item.item_id: {"2026-12-18": 5}}, period, [], now=NOW)
    days = [row[0] for row in summary.reliability]
    assert days == [f"2026-12-{d}" for d in range(17, 24)]
    # no activity is consistent; yesterday's rollup is not ready yet
    assert [row[3] for row in summary.reliability] == [True] * 6 + [None]
    assert "Trop récent" in summary.reliability[-1][4]


def test_the_strip_of_a_long_period_keeps_its_latest_days():
    days = ss.strip_days("2026-10-01T00:00:00.000Z", "2026-12-23T23:59:59.999Z")
    assert len(days) == 31 and days[-1] == "2026-12-23" and days[0] == "2026-11-23"


def test_old_offering_comparison_is_not_shown():
    offering = _result(OFFERING, "off", 10)
    period = PeriodConfig("custom", "2026-09-01T00:00:00.000Z", "2026-09-30T23:59:59.999Z", 29, True, False, "day")
    summary = ss.build_summary([offering], [], {offering.item.item_id: (5, 0)}, {}, period, [], now=NOW)
    assert summary.previous_hits is None and "30 jours" in summary.comparison_note
    assert "agrégats journaliers" in summary.warning


def test_reference_items_are_the_community_and_used_endpoints():
    offering = _result(OFFERING, "off", 1).item
    used, unused = _result(ENDPOINT, "used", 1, endpoint_use=2).item, _result(ENDPOINT, "unused", 1).item
    community = _result(COMMUNITY, "com", 1).item
    assert ss.reference_items([offering], [offering, used, unused, community]) == [used, community]


def test_french_formatting():
    assert fr_compact(3_369_473) == "3,37\u00a0M"
    assert fr_bytes(268_056_377_615) == "249,6\u00a0Go"
    assert fr_change(77, 100) == "−23\u00a0%"
    assert fr_change(10, 0) is None


def test_selecting_every_offering_headlines_the_community_total():
    offering = _result(OFFERING, "off", 40)
    community = _result(COMMUNITY, "com", 100)
    period = PeriodConfig("custom", "2026-09-01T00:00:00.000Z", "2026-09-30T23:59:59.999Z", 29, True, False, "day")
    previous = {community.item.item_id: (80, 0)}

    whole = ss.build_summary([offering], [community], previous, {}, period, [offering.item], now=NOW)
    assert (whole.level, whole.hits, whole.previous_hits, whole.share) == (COMMUNITY, 100, 80, 0.4)
    assert "détail par produit" in whole.warning

    other = _result(OFFERING, "other", 1).item
    partial = ss.build_summary([offering], [community], previous, {}, period, [offering.item, other], now=NOW)
    assert (partial.level, partial.hits, partial.share_label) == (OFFERING, 40, "Part de l'entrepôt couverte")


def test_consumption_and_data_are_two_scopes_with_their_own_comparison(fake_transport, api_client):
    from geoplateforme_usage_stats.core.models import USER_TOTAL
    from geoplateforme_usage_stats.net.summary_queries import direct_query, fetch_context

    offering = _result(OFFERING, "off", 10)
    total = _result(USER_TOTAL, "me", 7)
    assert ss.scopes_present([total, offering]) == ["producer", "consumer"]
    assert ss.scopes_present([total]) == ["consumer"]

    fake_transport.when("/off", lambda params: {"total": {"hits": 1}, "details": []})
    fake_transport.when("/me", lambda params: {"total": {"hits": 3}, "details": []})
    period = PeriodConfig("custom", "2026-12-14T00:00:00.000Z", "2026-12-20T23:59:59.999Z", 7, False, True, "day")
    window = (_utc(2026, 12, 7), _utc(2026, 12, 13, 23))
    context = fetch_context(direct_query(api_client, now=NOW), [offering, total], [], window, period, now=NOW)
    assert context.previous == {offering.item.item_id: (1, 0), total.item.item_id: (3, 0)}
