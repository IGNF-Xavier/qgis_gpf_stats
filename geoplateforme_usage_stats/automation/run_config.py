"""« Lancer une configuration »: what was set and saved in the window, run again
in Processing. It only chains the other algorithms."""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

from qgis.core import (
    QgsProcessing,
    QgsProcessingException,
    QgsProcessingParameterDateTime,
    QgsProcessingParameterEnum,
    QgsProcessingParameterFeatureSink,
    QgsProcessingParameterFile,
    QgsProcessingParameterFileDestination,
    QgsProcessingParameterString,
)

from ..core import automation, saved_config
from ..core.group_service import GroupService
from ..ui.settings_store import QgsGroupStore
from . import common

CUSTOM = [key for key, _ in automation.PERIODS].index("custom")


class RunConfiguration(common.Algorithm):
    NAME = "CONFIGURATION"
    FILE = "FICHIER"
    PERIOD = "PERIODE"
    FIRST_DAY = "PREMIER_JOUR"
    LAST_DAY = "DERNIER_JOUR"
    OUTPUT = "RESULTATS"
    SERIES = "SERIE"
    XLSX = "XLSX"

    def name(self):
        return "configuration"

    def displayName(self):
        return "Lancer une configuration enregistrée"

    def shortHelpString(self):
        return (
            "Refait l'interrogation enregistrée dans la fenêtre du plugin : mêmes objets, même période, même "
            "pas de temps.\n\n"
            "Donnez le nom d'une configuration enregistrée, ou le fichier qu'on vous a transmis.\n\n"
            "Période et jours sont facultatifs : vides, ceux de la configuration s'appliquent. Deux jours "
            "remplis remplacent la période.\n\n"
            "La connexion est celle choisie dans le plugin."
        )

    def initAlgorithm(self, config=None):
        names = QgsProcessingParameterString(self.NAME, "Configuration enregistrée", optional=True)
        names.setMetadata({"widget_wrapper": {"value_hints": [c.name for c in _store().load()]}})
        self.addParameter(names)
        self.addParameter(QgsProcessingParameterFile(
            self.FILE, "…ou fichier de configuration reçu", fileFilter="Configuration (*.json)", optional=True))
        self.addParameter(QgsProcessingParameterEnum(
            self.PERIOD, "Période (vide : celle de la configuration)",
            options=[label for _, label in automation.PERIODS], optional=True))
        for name, label in ((self.FIRST_DAY, "Premier jour (facultatif : remplace la période)"),
                            (self.LAST_DAY, "Dernier jour (facultatif : remplace la période)")):
            self.addParameter(QgsProcessingParameterDateTime(
                name, label, type=QgsProcessingParameterDateTime.Date, optional=True))
        self.addParameter(QgsProcessingParameterFeatureSink(
            self.OUTPUT, "Résultats par objet", type=QgsProcessing.TypeVector))
        self.addParameter(QgsProcessingParameterFeatureSink(
            self.SERIES, "Série par pas de temps", type=QgsProcessing.TypeVector, optional=True))
        self.addParameter(QgsProcessingParameterFileDestination(
            self.XLSX, "Classeur Excel", fileFilter="Classeur Excel (*.xlsx)", optional=True,
            createByDefault=False))

    def _configuration(self, parameters, context):
        """The configuration asked for, and the groups it refers to."""
        name = self.parameterAsString(parameters, self.NAME, context).strip()
        path = self.parameterAsString(parameters, self.FILE, context).strip()
        if bool(name) == bool(path):
            raise QgsProcessingException(
                "Donnez soit le nom d'une configuration enregistrée, soit un fichier de configuration.")
        if path:
            try:
                data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
            except (OSError, ValueError) as exc:
                raise QgsProcessingException(f"Fichier illisible : {path}") from exc
            config, shared = saved_config.import_data(data)
            # the file says what its groups hold: nothing is added to the plugin
            return config, [SimpleNamespace(group_id=g["group_id"], offering_ids=g["offering_ids"]) for g in shared]
        config = _store().get(name)
        if config is None:
            available = ", ".join(c.name for c in _store().load()) or "aucune"
            raise QgsProcessingException(f"Configuration introuvable : « {name} ». Enregistrées : {available}.")
        return config, GroupService(QgsGroupStore()).load()

    def process(self, parameters, context, feedback):
        import processing

        config, groups = self._configuration(parameters, context)
        for label in saved_config.expand(config, groups)[2]:
            feedback.pushWarning(f"Groupe disparu, ignoré : {label}")
        settings = saved_config.model_settings(config, groups, saved_config.recorded_ids(config))
        feedback.pushInfo(f"Configuration « {config.name} » : {saved_config.summary_text(config)}")

        def step(algorithm, values):
            return processing.run(f"{common.PROVIDER}:{algorithm}", values, context=context, feedback=feedback,
                                  is_child_algorithm=True)

        objects = step("objets", {
            "ENTREPOTS": settings["datastores"], "NIVEAUX": settings["levels"], "SELECTION": settings["selection"],
            "OBJETS": QgsProcessing.TEMPORARY_OUTPUT})["OBJETS"]

        override = None
        if parameters.get(self.PERIOD) not in (None, ""):
            override = self.parameterAsEnum(parameters, self.PERIOD, context)
        period = settings["period"] if override is None else override
        first, last = parameters.get(self.FIRST_DAY), parameters.get(self.LAST_DAY)
        if first in (None, "") and last in (None, "") and period == CUSTOM:
            first, last = settings["first_day"], settings["last_day"]
        xlsx = self.parameterAsFileOutput(parameters, self.XLSX, context)
        values = {
            "OBJETS": objects, "PERIODE": period, "PREMIER_JOUR": first or None, "DERNIER_JOUR": last or None,
            "PAS": settings["grain"], "DETAILS": settings["details"], "RESULTATS": parameters[self.OUTPUT],
            "POINTS": QgsProcessing.TEMPORARY_OUTPUT if xlsx else None,
        }
        if parameters.get(self.SERIES) is not None:
            values["SERIE"] = parameters[self.SERIES]
        answer = step("statistiques", values)
        outputs = {self.OUTPUT: answer["RESULTATS"]}
        if answer.get("SERIE"):
            outputs[self.SERIES] = answer["SERIE"]
        if xlsx:
            step("exporter", {"RESULTATS": answer["RESULTATS"], "POINTS": answer.get("POINTS"),
                              "PAS": settings["grain"], "XLSX": xlsx})
            outputs[self.XLSX] = xlsx
        return outputs


def _store() -> saved_config.ConfigStore:
    return saved_config.ConfigStore(QgsGroupStore())
