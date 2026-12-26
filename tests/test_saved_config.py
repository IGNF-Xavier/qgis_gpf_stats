import json
from datetime import date, datetime, timezone
from types import SimpleNamespace

import pytest

from geoplateforme_usage_stats.core import automation, saved_config as sc
from geoplateforme_usage_stats.core.group_service import GroupService, InMemoryGroupStore
from geoplateforme_usage_stats.core.models import (
    COMMUNITY, ENDPOINT, OFFERING, USER_TOTAL, CatalogItem, Group,
)

NOW = datetime(2026, 12, 24, 9, 30, tzinfo=timezone.utc)
GROUP = Group("g1", "Mes adresses", offering_ids=["off-a", "off-b"])
OFFERINGS = [CatalogItem(OFFERING, name, "/o", offering_id=name, datastore_id="ds-1") for name in ("off-a", "off-b")]
ENDPOINT_ITEM = CatalogItem(ENDPOINT, "WFS", "/e", endpoint_id="ep", datastore_id="ds-2")
TOTAL = CatalogItem(USER_TOTAL, "Moi", "/me", object_id="me")
GROUP_ENTRY = SimpleNamespace(item_id="group:g1", kind=sc.USER_GROUP, label="Mes adresses (2 offre(s))")
CATALOG_IDS = {"off-a", "off-b", "ds-2:ep", "user_total:me"}


def _capture(entries, period="last_month", **extra):
    values = dict(period=period, start=datetime(2026, 11, 3, 10, tzinfo=timezone.utc),
                  end=datetime(2026, 11, 9, 18, tzinfo=timezone.utc), details=True, grain="week", saved_at="x")
    values.update(extra)
    return sc.capture("Rapport", entries, [GROUP], OFFERINGS, **values)


def test_capture_records_objects_and_the_datastores_they_need():
    config = _capture([ENDPOINT_ITEM, TOTAL, GROUP_ENTRY])
    assert [o["id"] for o in config.objects] == ["ds-2:ep", "user_total:me", "group:g1"]
    assert config.datastores == ["ds-1", "ds-2"]  # ds-1 comes from the group, the account has none
    assert (config.first_day, config.last_day) == ("", "")


def test_only_fixed_dates_keep_days():
    config = _capture([TOTAL], period="custom")
    assert config.dates() == (date(2026, 11, 3), date(2026, 11, 9))


def test_nothing_is_saved_without_a_name_or_an_object():
    with pytest.raises(ValueError, match="nom"):
        sc.capture("  ", [TOTAL], [], [], period="last7", start=NOW, end=NOW, details=True, grain="auto", saved_at="")
    with pytest.raises(ValueError, match="objet"):
        sc.capture("x", [], [], [], period="last7", start=NOW, end=NOW, details=True, grain="auto", saved_at="")


def test_a_group_follows_its_present_composition():
    config = _capture([GROUP_ENTRY, TOTAL])
    recomposed = Group("g1", "Mes adresses", offering_ids=["off-c"])
    ids, kinds, gone = sc.expand(config, [recomposed])
    assert ids == ["off-c", "user_total:me"] and kinds == {OFFERING, USER_TOTAL} and gone == []
    assert not sc.is_loaded(config, [recomposed], CATALOG_IDS)
    assert sc.expand(config, [])[2] == ["Mes adresses (2 offre(s))"]


def test_model_settings_name_levels_datastores_and_objects():
    settings = sc.model_settings(_capture([ENDPOINT_ITEM, GROUP_ENTRY]), [GROUP], CATALOG_IDS)
    assert settings["selection"] == "ds-2:ep;off-a;off-b"
    assert [automation.LEVELS[i][0] for i in settings["levels"]] == [ENDPOINT, OFFERING]
    assert settings["datastores"] == "ds-1,ds-2"
    assert automation.PERIODS[settings["period"]][0] == "last_month"
    assert automation.GRAINS[settings["grain"]][0] == "week"


def test_a_group_that_grew_since_the_save_reads_every_datastore():
    grown = Group("g1", "Mes adresses", offering_ids=["off-a", "elsewhere"])
    assert sc.model_settings(_capture([GROUP_ENTRY]), [grown], CATALOG_IDS)["datastores"] == ""


def test_a_configuration_without_objects_left_cannot_be_exported():
    with pytest.raises(ValueError, match="plus aucun objet"):
        sc.model_settings(_capture([GROUP_ENTRY]), [], CATALOG_IDS)


def test_every_relative_period_can_be_run():
    for key, _ in automation.PERIODS:
        if key != "custom":
            start, end = automation.period_range(key, NOW)
            assert start < end <= NOW


def test_saved_models_keep_the_ranks_of_the_first_periods_and_grains():
    assert [k for k, _ in automation.PERIODS][:8] == [
        "last_week", "last_month", "last_quarter", "last_year", "current_month", "last7", "last30", "custom"]
    assert [k for k, _ in automation.GRAINS] == ["auto", "day", "week", "month", "raw"]


def test_every_grain_of_the_window_can_be_exported():
    from geoplateforme_usage_stats.core.period_service import GRAIN_CHOICES

    assert {k for k, _ in GRAIN_CHOICES} <= {k for k, _ in automation.GRAINS}


def test_store_replaces_by_name_and_deletes():
    store = sc.ConfigStore(InMemoryGroupStore())
    store.save(sc.SavedConfig("b", [{"id": "1", "kind": COMMUNITY, "label": "x"}]))
    store.save(sc.SavedConfig("A"))
    store.save(sc.SavedConfig("B", period="last7"))
    assert [(c.name, c.period) for c in store.load()] == [("A", "last_month"), ("B", "last7")]
    assert store.get("b").name == "B"
    store.delete("a")
    assert [c.name for c in store.load()] == ["B"]


WFS = CatalogItem(OFFERING, "Adresses · Démo", "/o", offering_id="off-a", offering_name="Adresses", datastore_id="ds-2",
                  datastore_name="Démo", endpoint_id="ep", service_type="WFS")
SERVICE = CatalogItem(ENDPOINT, "Diffusion WFS · Démo", "/e", endpoint_id="ep", datastore_id="ds-2",
                      datastore_name="Démo", service_type="WFS")


def test_a_card_tells_the_services_and_the_data_concerned():
    config = sc.capture("x", [SERVICE, GROUP_ENTRY, TOTAL], [Group("g1", "g", offering_ids=["off-a"])], [WFS],
                        period="last_month", start=NOW, end=NOW, details=True, grain="week",
                        saved_at="2026-12-20T10:00:00+00:00")
    assert sc.described_objects(config) == [
        ("Service", "Diffusion WFS", "WFS", "Adresses"),
        ("Groupe", "Mes adresses (2 offre(s))", "WFS", "Adresses"),
        ("Ma consommation", "Moi", "tous services", "tout ce que vous consommez"),
    ]
    assert sc.described_settings(config, NOW) == [
        ("Période", "Dernier mois complet : lancée aujourd'hui, du 01/11/2026 au 30/11/2026"),
        ("Détail temporel", "par semaine"), ("Entrepôt(s)", "Démo"), ("Enregistrée le", "20/12/2026")]
    assert sc.recorded_ids(config) == {"ds-2:ep", "off-a", "user_total:me"}


def test_the_description_travels_with_the_shared_file():
    config = sc.capture(
        "x", [SERVICE], [], [WFS], period="last7", start=NOW, end=NOW, details=False, grain="auto", saved_at="")
    received, _ = sc.import_data(json.loads(json.dumps(sc.export_data(config, [])[0])))
    assert sc.described_objects(received) == sc.described_objects(config)
    assert sc.described_settings(received, NOW)[1] == ("Détail temporel", "totaux seuls")


def test_an_old_entry_without_description_still_shows():
    config = sc.SavedConfig("x", [{"id": "a", "kind": ENDPOINT, "label": "WFS"}])
    assert sc.described_objects(config) == [("Service", "WFS", "", "")]


def test_store_renames_and_duplicates():
    store = sc.ConfigStore(InMemoryGroupStore())
    store.save(sc.SavedConfig("A", period="last7"))
    store.save(sc.SavedConfig("B"))
    assert store.duplicate("a") == "A (copie)" and store.duplicate("A") == "A (copie 2)"
    store.rename("A", " B ")  # the caller has asked before replacing
    assert [(c.name, c.period) for c in store.load()] == [
        ("A (copie 2)", "last7"), ("A (copie)", "last7"), ("B", "last7")]
    store.rename("B", "  ")
    assert store.get("B") is not None


def test_the_list_describes_a_configuration():
    config = _capture([ENDPOINT_ITEM, TOTAL, GROUP_ENTRY], period="custom")
    assert sc.period_text(config) == "du 03/11/2026 au 09/11/2026"
    assert sc.content_text(config) == "1 service, 1 groupe, 1 consommation totale"
    assert sc.period_text(_capture([TOTAL])) == "Dernier mois complet"
    assert sc.summary_text(_capture([TOTAL])) == "Dernier mois complet  ·  par semaine  ·  1 consommation totale"
    assert sc.summary_text(_capture([TOTAL], details=False)).split("  ·  ")[1] == "totaux seuls"


def test_a_shared_file_brings_its_groups_and_no_key():
    key = SimpleNamespace(item_id="user_key:k", kind="user_key", label="ma clé")
    data, personal = sc.export_data(_capture([ENDPOINT_ITEM, GROUP_ENTRY, key]), [GROUP])
    assert personal == 1 and "ma clé" not in str(data) and "user_key" not in str(data)
    config, groups = sc.import_data(json.loads(json.dumps(data)))
    assert [o["id"] for o in config.objects] == ["ds-2:ep", "group:g1"]
    assert groups[0]["offering_ids"] == ["off-a", "off-b"]
    with pytest.raises(ValueError, match="ne se partagent pas"):
        sc.export_data(_capture([key]), [])


@pytest.mark.parametrize("damage", [
    lambda d: d.update(format="autre"),
    lambda d: d.pop("configuration"),
    lambda d: d["configuration"].update(name="  "),
    lambda d: d["configuration"].update(period="toujours"),
    lambda d: d["configuration"].update(period="custom", first_day="2026-13-01", last_day="2026-12-02"),
    lambda d: d["configuration"].update(first_day="x') OR ('1'='1"),
    lambda d: d["configuration"].update(objects=[{"id": "a;b", "kind": "endpoint", "label": "x"}]),
    lambda d: d["configuration"].update(objects=[{"id": "a", "kind": "script", "label": "x"}]),
    lambda d: d["configuration"].update(objects="abc"),
    lambda d: d.update(groups=[{"group_id": "g"}]),
])
def test_a_damaged_or_foreign_file_is_refused(damage):
    data, _ = sc.export_data(_capture([ENDPOINT_ITEM]), [])
    damage(data)
    with pytest.raises(ValueError, match="n'est pas une configuration"):
        sc.import_data(data)
    with pytest.raises(ValueError):
        sc.import_data([1, 2])


def test_imported_groups_never_change_the_local_ones():
    service = GroupService(InMemoryGroupStore())
    local = service.create([], "Mes adresses")
    local = service.set_offering_ids(local, local[0].group_id, ["off-a", "off-b"])
    data, _ = sc.export_data(_capture([GROUP_ENTRY]), [GROUP])

    config, shared = sc.import_data(data)
    groups, added = sc.merge_groups(config, shared, local, service)
    assert added == [] and config.objects[0]["id"] == "group:" + local[0].group_id  # same content: reused

    shared[0]["offering_ids"] = ["off-c"]
    config, _ = sc.import_data(data)
    groups, added = sc.merge_groups(config, shared, local, service)
    assert added == ["Mes adresses (importé)"] and len(groups) == 2
    assert groups[0].offering_ids == ["off-a", "off-b"]
    assert sc.expand(config, groups)[0] == ["off-c"]

    config, shared = sc.import_data(data)  # the same file a second time
    shared[0]["offering_ids"] = ["off-c"]
    again, added = sc.merge_groups(config, shared, groups, service)
    assert added == [] and len(again) == 2 and config.objects[0]["id"] == "group:" + groups[1].group_id
