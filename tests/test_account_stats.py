from datetime import datetime, timezone

from geoplateforme_usage_stats.core.cache_service import FileCacheStore, load_catalog, save_catalog
from geoplateforme_usage_stats.core.models import COMMUNITY, KEY_ACCESS, USER_KEY, USER_TOTAL
from geoplateforme_usage_stats.net.api_client import TransportResponse
from geoplateforme_usage_stats.net.catalog_service import build_catalog
from geoplateforme_usage_stats.net.stats_service import PAGE_SIZE, fetch_stats


def _wire(fake_transport):
    fake_transport.when(
        "/users/me",
        lambda params: {"communities_member": [{"community": {"_id": "com-1", "datastore": "ds-1", "name": "DS 1"}}]},
    )
    fake_transport.when("/users/me/permissions", lambda params: [])
    fake_transport.when("/users/me/keys", lambda params: [{"_id": "k-1", "name": "cle", "type": "HASH"}])
    fake_transport.when(
        "/users/me/keys/k-1/accesses",
        lambda params: [{"_id": "a-1", "offering": {"_id": "off-1", "layer_name": "COUCHE", "type": "WFS"}}],
    )
    for part in ("offerings", "endpoints", "permissions"):
        fake_transport.when(f"/datastores/ds-1/{part}", lambda params: [])


def test_account_objects_and_their_routes(fake_transport, api_client, tmp_path):
    _wire(fake_transport)
    catalog = build_catalog(api_client)
    by_kind = {item.kind: item for item in catalog.items}

    assert by_kind[USER_TOTAL].stats_path == "/users/me/stats"
    assert by_kind[USER_KEY].stats_path == "/users/me/keys/k-1/stats"
    assert by_kind[KEY_ACCESS].stats_path == "/users/me/keys/k-1/accesses/a-1/stats"
    assert by_kind[COMMUNITY].stats_path == "/communities/com-1/stats"
    assert len({item.item_id for item in catalog.items}) == 4
    assert by_kind[KEY_ACCESS].scope == "consumer" and by_kind[COMMUNITY].scope == "producer"

    store = FileCacheStore(str(tmp_path))
    save_catalog(store, catalog)
    assert load_catalog(store).items == catalog.items


def test_keys_failure_does_not_block_the_load(fake_transport, api_client):
    _wire(fake_transport)
    fake_transport.when("/users/me/keys", lambda params: TransportResponse(status=403, headers={}, body=b""))
    catalog = build_catalog(api_client)
    assert [e.stage for e in catalog.errors] == ["keys"]
    assert {item.kind for item in catalog.items} == {USER_TOTAL, COMMUNITY}


def test_datastore_filter_applies_to_communities_only(fake_transport, api_client):
    _wire(fake_transport)
    kinds = {item.kind for item in build_catalog(api_client, datastore_filter=set()).items}
    assert kinds == {USER_TOTAL, USER_KEY, KEY_ACCESS}


def test_stats_detail_is_read_in_large_pages(fake_transport, api_client):
    _wire(fake_transport)
    item = next(i for i in build_catalog(api_client).items if i.kind == USER_TOTAL)
    point = {"begin_date": "2026-12-20T00:00:00.000Z", "end_date": "2026-12-20T00:05:00.000Z", "hits": 1, "data_transfer": 1}
    fake_transport.when(
        "/users/me/stats",
        lambda params: {"total": {"hits": PAGE_SIZE + 1}, "details": [point] * (PAGE_SIZE if params["page"] == "1" else 1)},
    )
    result = fetch_stats(api_client, item, "s", "e", details_requested=True)
    assert len(result.points) == PAGE_SIZE + 1
    assert fake_transport.call_count("/users/me/stats") == 2


def test_old_period_reaching_today_is_completed_with_a_recent_query(fake_transport, api_client):
    _wire(fake_transport)
    item = next(i for i in build_catalog(api_client).items if i.kind == USER_TOTAL)
    now = datetime(2026, 12, 24, 8, tzinfo=timezone.utc)

    def handler(params):
        recent = params["start"] >= "2026-11-25"
        day = "2026-12-23" if recent else "2026-11-01"
        total = {"hits": 5 if recent else 100, "begin_date": f"{day}T00:00:00.000Z", "end_date": f"{day}T23:00:00.000Z"}
        return {"total": total, "details": [{**total, "data_transfer": 1}]}

    fake_transport.when("/users/me/stats", handler)
    result = fetch_stats(api_client, item, "2026-10-01T00:00:00.000Z", "2026-12-24T08:00:00.000Z", True, now=now)
    windows = [(p["start"], p["end"]) for path, p in fake_transport.call_log if path == "/users/me/stats"]
    assert windows == [
        ("2026-10-01T00:00:00.000Z", "2026-11-24T23:59:59.999Z"),
        ("2026-11-25T00:00:00.000Z", "2026-12-24T08:00:00.000Z"),
    ]
    assert result.hits == 105 and len(result.points) == 2
    assert result.first_activity.startswith("2026-11-01") and result.last_activity.startswith("2026-12-23")


def test_recent_part_of_a_split_period_is_grouped_by_day(fake_transport, api_client):
    _wire(fake_transport)
    item = next(i for i in build_catalog(api_client).items if i.kind == USER_TOTAL)
    now = datetime(2026, 12, 24, 8, tzinfo=timezone.utc)

    def handler(params):
        if params["start"] < "2026-11-25":
            return {"total": {}, "details": []}
        slot = {"begin_date": "2026-12-01T00:00:00.000Z", "end_date": "2026-12-01T00:05:00.000Z", "hits": 2, "data_transfer": 3}
        return {"total": {"hits": 4, "data_transfer": 6}, "details": [slot, slot]}

    fake_transport.when("/users/me/stats", handler)
    result = fetch_stats(api_client, item, "2026-10-01T00:00:00.000Z", "2026-12-24T08:00:00.000Z", True, now=now)
    assert [(p.hits, p.data_transfer) for p in result.points] == [(4, 6)]


def test_closed_or_recent_periods_are_queried_once(fake_transport, api_client):
    _wire(fake_transport)
    item = next(i for i in build_catalog(api_client).items if i.kind == USER_TOTAL)
    now = datetime(2026, 12, 24, 8, tzinfo=timezone.utc)
    fake_transport.when("/users/me/stats", lambda params: {"total": {}, "details": []})
    fetch_stats(api_client, item, "2026-10-01T00:00:00.000Z", "2026-11-01T00:00:00.000Z", True, now=now)
    fetch_stats(api_client, item, "2026-12-01T00:00:00.000Z", "2026-12-24T08:00:00.000Z", True, now=now)
    assert fake_transport.call_count("/users/me/stats") == 2
