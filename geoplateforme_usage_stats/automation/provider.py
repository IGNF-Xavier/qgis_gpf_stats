"""Toolbox entry « Géoplateforme – statistiques »: the algorithms the whole
plugin runs on, and the ready-made models shipped in ``models/``."""
from __future__ import annotations

from pathlib import Path

from qgis.core import (
    Qgis,
    QgsApplication,
    QgsMessageLog,
    QgsProcessingModelAlgorithm,
    QgsProcessingProvider,
)

from .common import PROVIDER
from .datastores import Datastores
from .exports import ExportDatastores, ExportResults
from .list_objects import ListObjects
from .run_config import RunConfiguration
from .usage_stats import UsageStats

MODELS = Path(__file__).resolve().parent.parent / "models"
ALGORITHMS = (Datastores, ListObjects, UsageStats, ExportResults, ExportDatastores, RunConfiguration)


_registered = []  # Python destroys a provider nobody holds: its algorithms then fail


def register() -> "Provider":
    provider = Provider()
    _registered[:] = [provider]
    QgsApplication.processingRegistry().addProvider(provider)
    # A provider is loaded before it is registered: the steps of a model are
    # only known, and its outputs only created, after this second pass.
    provider.refreshAlgorithms()
    return provider


class Provider(QgsProcessingProvider):
    def id(self):
        return PROVIDER

    def name(self):
        return "Géoplateforme – statistiques"

    def icon(self):
        return QgsApplication.getThemeIcon("/processingAlgorithm.svg")

    def loadAlgorithms(self):
        for algorithm in ALGORITHMS:
            self.addAlgorithm(algorithm())
        for path in sorted(MODELS.glob("*.model3")):
            model = QgsProcessingModelAlgorithm()
            if model.fromFile(str(path)):
                self.addAlgorithm(model)
            else:
                QgsMessageLog.logMessage(
                    f"Modèle illisible : {path.name}", "Géoplateforme", Qgis.MessageLevel.Warning)
