"""A query saved to be run again: what was selected, over which period.
Pure Python, no Qt; the storage is injected like the one of the groups."""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from typing import Iterable, Optional

from .automation import GRAINS, LEVELS, PERIODS, PRODUCER_LEVELS, period_range
from .models import COMMUNITY, CONSUMER_PERMISSION, ENDPOINT, KEY_ACCESS, OFFERING, PRODUCER_PERMISSION, USER_KEY, USER_TOTAL

SETTINGS_KEY = "geoplateforme_usage_stats/saved_configs"
USER_GROUP = "user_group"  # kind of a group in the producer selection
GROUP_PREFIX = "group:"

@dataclass
class SavedConfig:
    name: str
    # {"id", "kind", "label"} and, to describe it: "type" of service, "datastore",
    # "data" (names of the data served) and, for a group, "members"
    objects: list = field(default_factory=list)
    period: str = "last_month"  # key of automation.PERIODS
    first_day: str = ""  # ISO dates, only with "custom"
    last_day: str = ""
    details: bool = True
    grain: str = "auto"
    datastores: list = field(default_factory=list)  # ids holding the producer objects
    saved_at: str = ""
    hide_unused: bool = False  # « hide the endpoints without offering » of the window

    def as_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "SavedConfig":
        known = {name for name in cls.__dataclass_fields__}
        return cls(**{key: value for key, value in data.items() if key in known})

    def dates(self) -> tuple[Optional[date], Optional[date]]:
        return tuple(date.fromisoformat(value) if value else None for value in (self.first_day, self.last_day))


class ConfigStore:
    def __init__(self, store):
        """``store`` offers ``get_raw(key)`` and ``set_raw(key, value)``."""
        self._store = store

    def load(self) -> list[SavedConfig]:
        try:
            data = json.loads(self._store.get_raw(SETTINGS_KEY) or "[]")
            configs = [SavedConfig.from_dict(entry) for entry in data]
        except (ValueError, TypeError):
            return []
        return sorted(configs, key=lambda c: c.name.casefold())

    def get(self, name: str) -> Optional[SavedConfig]:
        return next((c for c in self.load() if c.name.casefold() == name.casefold()), None)

    def save(self, config: SavedConfig) -> None:
        """Replaces the configuration of the same name, whatever its case."""
        others = [c for c in self.load() if c.name.casefold() != config.name.casefold()]
        self._write(others + [config])

    def delete(self, name: str) -> None:
        self._write([c for c in self.load() if c.name.casefold() != name.casefold()])

    def rename(self, name: str, new_name: str) -> None:
        """Replaces any other configuration already called ``new_name``."""
        config = self.get(name)
        if config is None or not new_name.strip():
            return
        self.delete(name)
        config.name = new_name.strip()
        self.save(config)

    def duplicate(self, name: str) -> str:
        """Returns the name of the copy."""
        config = self.get(name)
        if config is None:
            return ""
        taken = {c.name.casefold() for c in self.load()}
        copy, number = f"{config.name} (copie)", 2
        while copy.casefold() in taken:
            copy, number = f"{config.name} (copie {number})", number + 1
        config.name = copy
        self.save(config)
        return copy

    def _write(self, configs: list[SavedConfig]) -> None:
        self._store.set_raw(SETTINGS_KEY, json.dumps([c.as_dict() for c in configs], ensure_ascii=False))


# -- what the list shows ------------------------------------------------------
_COUNTED = (
    (COMMUNITY, "total d'entrepôt", "totaux d'entrepôt"), (ENDPOINT, "service", "services"),
    (OFFERING, "offre", "offres"), (USER_GROUP, "groupe", "groupes"),
    (PRODUCER_PERMISSION, "permission accordée", "permissions accordées"),
    (USER_TOTAL, "consommation totale", "consommations totales"), (USER_KEY, "clé", "clés"),
    (KEY_ACCESS, "accès de clé", "accès de clés"), (CONSUMER_PERMISSION, "permission reçue", "permissions reçues"),
)


def period_text(config: SavedConfig) -> str:
    if config.period == "custom":
        first, last = config.dates()
        return f"du {first:%d/%m/%Y} au {last:%d/%m/%Y}" if first and last else "dates fixes"
    return dict(PERIODS).get(config.period, config.period)


def content_text(config: SavedConfig) -> str:
    counts = {}
    for entry in config.objects:
        counts[entry["kind"]] = counts.get(entry["kind"], 0) + 1
    return ", ".join(f"{counts[kind]} {one if counts[kind] == 1 else many}"
                     for kind, one, many in _COUNTED if kind in counts)


def _step_text(config: SavedConfig) -> str:
    if not config.details:
        return "totaux seuls"
    return {"auto": "automatique", "day": "par jour", "week": "par semaine", "month": "par mois",
            "raw": "points bruts"}.get(config.grain, config.grain)


def summary_text(config: SavedConfig) -> str:
    """One line: the period, the time step, what is queried."""
    parts = [period_text(config)]
    if not config.details or config.grain != "auto":
        parts.append(_step_text(config))
    parts.append(content_text(config))
    return "  ·  ".join(part for part in parts if part)


_NATURES = {
    COMMUNITY: "Total de l'entrepôt", ENDPOINT: "Service", OFFERING: "Offre", USER_GROUP: "Groupe",
    PRODUCER_PERMISSION: "Permission accordée", USER_TOTAL: "Ma consommation", USER_KEY: "Clé",
    KEY_ACCESS: "Accès de clé", CONSUMER_PERMISSION: "Permission reçue",
}
_EVERYTHING = {
    COMMUNITY: "toutes les données de l'entrepôt", USER_TOTAL: "tout ce que vous consommez",
    USER_KEY: "tout ce que la clé consomme",
}


def described_objects(config: SavedConfig) -> list[tuple[str, str, str, str]]:
    """One (nature, name, service, data) per object, from what was recorded."""
    rows = []
    for entry in config.objects:
        name, datastore = entry["label"], entry.get("datastore", "")
        if datastore and name.endswith(f" · {datastore}"):
            name = name[:-len(datastore) - 3]
        data = entry.get("data") or []
        served = ", ".join(data[:12]) + (f" … (+ {len(data) - 12})" if len(data) > 12 else "")
        service = entry.get("type", "") or ("tous services" if entry["kind"] in _EVERYTHING else "")
        rows.append((_NATURES.get(entry["kind"], entry["kind"]), name, service,
                     served or _EVERYTHING.get(entry["kind"], "")))
    return rows


def described_settings(config: SavedConfig, now: datetime) -> list[tuple[str, str]]:
    """The period as it would be queried ``now``, the time step, the datastores."""
    lines = []
    try:
        start, end = period_range(config.period, now, *config.dates())
        dates = f"du {start:%d/%m/%Y} au {end:%d/%m/%Y}"
        lines.append(("Période", period_text(config) if config.period == "custom"
                      else f"{period_text(config)} : lancée aujourd'hui, {dates}"))
    except ValueError:
        lines.append(("Période", period_text(config)))
    lines.append(("Détail temporel", _step_text(config)))
    datastores = sorted({name for entry in config.objects
                         for name in entry.get("datastore", "").split(", ") if name}, key=str.casefold)
    if datastores:
        lines.append(("Entrepôt(s)", ", ".join(datastores)))
    saved = saved_on(config)
    if saved:
        lines.append(("Enregistrée le", saved))
    return lines


def saved_on(config: SavedConfig) -> str:
    try:
        return f"{datetime.fromisoformat(config.saved_at):%d/%m/%Y}"
    except ValueError:
        return ""


# -- sharing ------------------------------------------------------------------
FILE_FORMAT = "geoplateforme_usage_stats/configuration"
# Keys and their accesses belong to one account: useless to anyone else.
PERSONAL_KINDS = frozenset({USER_KEY, KEY_ACCESS})


def export_data(config: SavedConfig, groups: Iterable) -> tuple[dict, int]:
    """The content of a file to hand over, with the composition of its groups,
    and the number of personal objects left out. No credential is involved."""
    objects = [entry for entry in config.objects if entry["kind"] not in PERSONAL_KINDS]
    if not objects:
        raise ValueError("Cette configuration ne contient que vos clés et leurs accès : ils sont propres à votre "
                         "compte et ne se partagent pas.")
    by_group = {group.group_id: group for group in groups}
    used = [by_group[gid] for gid in (e["id"][len(GROUP_PREFIX):] for e in objects if e["kind"] == USER_GROUP)
            if gid in by_group]
    data = config.as_dict()
    data["objects"] = objects
    shared = [{"group_id": g.group_id, "name": g.name, "description": g.description, "color": g.color,
               "offering_ids": list(g.offering_ids)} for g in used]
    return {"format": FILE_FORMAT, "version": 1, "configuration": data, "groups": shared}, (
        len(config.objects) - len(objects))


def _texts(values) -> list[str]:
    if not isinstance(values, list) or not all(isinstance(v, str) and v and ";" not in v for v in values):
        raise ValueError
    return list(values)


def _checked(entry: dict) -> dict:
    """An object of a shared file, reduced to the known fields."""
    record = {"id": entry["id"], "kind": entry["kind"], "label": str(entry["label"]),
              "type": str(entry.get("type", "")), "datastore": str(entry.get("datastore", ""))}
    data = entry.get("data", [])
    if not isinstance(data, list):
        raise ValueError
    record["data"] = [str(name) for name in data]
    if "members" in entry:
        record["members"] = _texts(entry["members"])
    return record


def import_data(data) -> tuple[SavedConfig, list[dict]]:
    """Reads the content of a shared file. It comes from outside: every field
    is checked, and anything unexpected is refused."""
    refused = ValueError("Ce fichier n'est pas une configuration exportée par ce plugin.")
    try:
        if data["format"] != FILE_FORMAT or data["version"] != 1:
            raise refused
        config = SavedConfig.from_dict(data["configuration"])
        kinds = {kind for kind, _, _ in _COUNTED}
        _texts([entry["id"] for entry in config.objects])
        config.objects = [_checked(entry) for entry in config.objects]
        if not (isinstance(config.name, str) and config.name.strip() and config.objects
                and all(e["kind"] in kinds for e in config.objects)
                and config.period in dict(PERIODS) and config.grain in dict(GRAINS)):
            raise refused
        first, last = config.dates()
        if config.period == "custom" and not (first and last and first <= last):
            raise refused
        config.name = config.name.strip()
        config.details = bool(config.details)
        config.hide_unused = bool(config.hide_unused)
        config.datastores = _texts(config.datastores)
        config.saved_at = str(config.saved_at)
        groups = [{"group_id": _texts([g["group_id"]])[0], "name": str(g["name"]).strip() or "Groupe",
                   "description": str(g.get("description", "")), "color": str(g.get("color", "")),
                   "offering_ids": _texts(g["offering_ids"])} for g in data.get("groups", [])]
    except (KeyError, TypeError, ValueError, AttributeError):
        raise refused from None
    return config, groups


def merge_groups(config: SavedConfig, shared: list[dict], groups: list, service) -> tuple[list, list[str]]:
    """Makes the groups of an imported configuration exist locally, without ever
    changing one of the user's: an identical group is reused, otherwise the
    shared one is added, under another name if needed. ``config`` is updated to
    point at the local groups; returns the groups and the names added."""
    added = []
    for incoming in shared:
        # also the copy made by an earlier import of the same file
        names = re.compile(re.escape(incoming["name"]) + r"( \(importé( \d+)?\))?", re.IGNORECASE)
        same = next((g for g in groups
                     if (g.group_id == incoming["group_id"] or names.fullmatch(g.name))
                     and sorted(g.offering_ids) == sorted(incoming["offering_ids"])), None)
        if same is None:
            taken = {g.name.casefold() for g in groups}
            name, number = incoming["name"], 1
            while name.casefold() in taken:
                name = f"{incoming['name']} (importé{'' if number == 1 else f' {number}'})"
                number += 1
            groups = service.create(groups, name, incoming["description"], incoming["color"])
            new_id = next(g.group_id for g in groups if g.name == name)
            groups = service.set_offering_ids(groups, new_id, incoming["offering_ids"])
            same = next(g for g in groups if g.group_id == new_id)
            added.append(same.name)
        for entry in config.objects:
            if entry["kind"] == USER_GROUP and entry["id"] == GROUP_PREFIX + incoming["group_id"]:
                entry.update(id=GROUP_PREFIX + same.group_id,
                             label=f"{same.name} ({len(same.offering_ids)} offre(s))")
    return groups, added


def _described(offerings: list) -> dict:
    """What a set of offerings serves: types of service, datastores, data."""
    def joined(values):
        return ", ".join(sorted({v for v in values if v}, key=str.casefold))

    names = sorted({item.offering_name or item.label for item in offerings}, key=str.casefold)
    return {"type": joined(item.service_type for item in offerings),
            "datastore": joined(item.datastore_name for item in offerings), "data": names}


def capture(name: str, entries: Iterable, groups: Iterable, offerings: Iterable, *, period: str,
            start: datetime, end: datetime, details: bool, grain: str, saved_at: str,
            hide_unused: bool = False) -> SavedConfig:
    """``entries`` are the objects and groups of the two selection lists."""
    name = name.strip()
    if not name:
        raise ValueError("Donnez un nom à la configuration.")
    entries = list(entries)
    if not entries:
        raise ValueError("Ajoutez au moins un objet dans la liste des éléments sélectionnés.")
    by_group = {group.group_id: group for group in groups}
    offered = {item.offering_id: item for item in offerings}
    objects, datastores = [], set()
    for entry in entries:
        record = {"id": entry.item_id, "kind": entry.kind, "label": entry.label}
        if entry.kind == USER_GROUP:
            group = by_group.get(entry.item_id[len(GROUP_PREFIX):])
            members = list(group.offering_ids) if group else []
            served = [offered[oid] for oid in members if oid in offered]
            datastores.update(item.datastore_id for item in served)
            record["members"] = members
            record.update(_described(served))
        else:
            if entry.kind in PRODUCER_LEVELS:
                datastores.add(entry.datastore_id)
            if entry.kind == OFFERING:
                record.update(_described([entry]))
            elif entry.kind == ENDPOINT:
                served = [item for item in offered.values()
                          if (item.datastore_id, item.endpoint_id) == (entry.datastore_id, entry.endpoint_id)]
                record.update(_described(served), type=entry.service_type, datastore=entry.datastore_name)
            else:
                record.update(type=getattr(entry, "service_type", ""),
                              datastore=getattr(entry, "datastore_name", ""), data=[])
        objects.append(record)
    custom = period == "custom"
    return SavedConfig(
        name=name, objects=objects, period=period,
        first_day=start.date().isoformat() if custom else "", last_day=end.date().isoformat() if custom else "",
        details=bool(details), grain=grain, datastores=sorted(datastores - {""}), saved_at=saved_at,
        hide_unused=bool(hide_unused))


def expand(config: SavedConfig, groups: Iterable) -> tuple[list[str], set, list[str]]:
    """Identifiers and kinds of the objects to query, groups replaced by their
    present offerings, and the names of the groups that no longer exist."""
    by_group = {group.group_id: group for group in groups}
    ids, kinds, gone = [], set(), []
    for entry in config.objects:
        if entry["kind"] == USER_GROUP:
            group = by_group.get(entry["id"][len(GROUP_PREFIX):])
            if group is None:
                gone.append(entry["label"])
                continue
            members, kind = list(group.offering_ids), OFFERING
        else:
            members, kind = [entry["id"]], entry["kind"]
        kinds.add(kind)
        ids.extend(oid for oid in members if oid not in ids)
    return ids, kinds, gone


def recorded_ids(config: SavedConfig) -> set:
    """What existed when the configuration was saved, group members included."""
    ids = set()
    for entry in config.objects:
        ids.update(entry.get("members", []) if entry["kind"] == USER_GROUP else [entry["id"]])
    return ids


def is_loaded(config: SavedConfig, groups: Iterable, catalog_ids: set) -> bool:
    """Whether a loaded catalog holds everything the configuration needs."""
    ids, _, _ = expand(config, groups)
    return set(ids) <= catalog_ids


def model_settings(config: SavedConfig, groups: Iterable, catalog_ids: set) -> dict:
    """What a Processing model needs to run the same query without the window."""
    ids, kinds, gone = expand(config, groups)
    if not ids:
        raise ValueError("La configuration ne contient plus aucun objet (groupes supprimés ou vides).")
    has_group = any(entry["kind"] == USER_GROUP for entry in config.objects)
    # A group recomposed since the save may reach a datastore that was not recorded.
    all_datastores = has_group and not set(ids) <= catalog_ids
    grains = [key for key, _ in GRAINS]
    return {
        "levels": [rank for rank, (kind, _) in enumerate(LEVELS) if kind in kinds],
        "datastores": "" if all_datastores else ",".join(config.datastores),
        "selection": ";".join(ids),
        "period": [key for key, _ in PERIODS].index(config.period),
        "first_day": config.first_day,
        "last_day": config.last_day,
        "details": config.details,
        "grain": grains.index(config.grain) if config.grain in grains else 0,
    }
