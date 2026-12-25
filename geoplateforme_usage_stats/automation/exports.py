"""The plugin's exports (Excel and CSV), from the tables of the other algorithms."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from qgis.core import (
    QgsProcessing,
    QgsProcessingException,
    QgsProcessingOutputString,
    QgsProcessingParameterEnum,
    QgsProcessingParameterFeatureSource,
    QgsProcessingParameterFileDestination,
    QgsProcessingParameterFolderDestination,
    QgsProcessingParameterString,
)

from ..core import automation, tables
from ..core.export_context import build_export_context
from ..core.group_service import GroupService
from ..core.period_service import build_period_config, parse_iso
from ..exporters import csv_exporter, datastore_csv_exporter
from ..ui.settings_store import QgsGroupStore
from . import common

FILES = "FICHIERS"


class ExportResults(common.Algorithm):
    RESULTS = "RESULTATS"
    POINTS = "POINTS"
    ERRORS = "ERREURS"
    GRAIN = "PAS"
    XLSX = "XLSX"
    FOLDER = "DOSSIER_CSV"
    PREFIX = "PREFIXE"

    def name(self):
        return "exporter"

    def displayName(self):
        return "Exporter les résultats (Excel, CSV)"

    def shortHelpString(self):
        return (
            "Écrit le classeur Excel et les fichiers CSV du plugin à partir des tables de « Statistiques "
            "d'usage ». Sans la table « Détail fourni par la plateforme », les feuilles d'évolution sont "
            "vides.\n\nLes groupes d'offres composés dans le plugin sont repris."
        )

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterFeatureSource(
            self.RESULTS, "Résultats par objet", types=[QgsProcessing.TypeVector]))
        self.addParameter(QgsProcessingParameterFeatureSource(
            self.POINTS, "Détail fourni par la plateforme", types=[QgsProcessing.TypeVector], optional=True))
        self.add_advanced(QgsProcessingParameterFeatureSource(
            self.ERRORS, "Erreurs de chargement", types=[QgsProcessing.TypeVector], optional=True))
        self.addParameter(QgsProcessingParameterEnum(
            self.GRAIN, "Pas de temps des évolutions", options=[label for _, label in automation.GRAINS],
            defaultValue=0))
        self.addParameter(QgsProcessingParameterFileDestination(
            self.XLSX, "Classeur Excel", fileFilter="Classeur Excel (*.xlsx)", optional=True,
            createByDefault=False))
        self.addParameter(QgsProcessingParameterFolderDestination(
            self.FOLDER, "Dossier des fichiers CSV", optional=True, createByDefault=False))
        self.addParameter(QgsProcessingParameterString(
            self.PREFIX, "Début du nom des fichiers CSV", defaultValue="stats_geoplateforme"))
        self.addOutput(QgsProcessingOutputString(FILES, "Fichiers écrits"))

    def process(self, parameters, context, feedback):
        rows = common.read_table(self, parameters, self.RESULTS, context)
        if not rows:
            raise QgsProcessingException("La table des résultats est vide.")
        results = tables.results_from_rows(rows, common.read_table(self, parameters, self.POINTS, context))
        start, end = parse_iso(str(rows[0].get("period_start"))), parse_iso(str(rows[0].get("period_end")))
        if start is None or end is None:
            raise QgsProcessingException("La table des résultats ne contient pas la période.")
        config = build_period_config(
            str(rows[0].get("period_preset") or "custom"), start, end, bool(rows[0].get("details_requested")),
            automation.GRAINS[self.parameterAsEnum(parameters, self.GRAIN, context)][0], datetime.now(timezone.utc))
        errors = tables.errors_from_rows(common.read_table(self, parameters, self.ERRORS, context))
        export = build_export_context(results, GroupService(QgsGroupStore()).load(), config, errors)

        outputs, written = {}, []
        path = self.parameterAsFileOutput(parameters, self.XLSX, context)
        if path:
            from ..exporters.xlsx_exporter import export_workbook

            export_workbook(path, export)
            outputs[self.XLSX] = path
            written.append(path)
        folder = self.parameterAsString(parameters, self.FOLDER, context)
        if folder:
            Path(folder).mkdir(parents=True, exist_ok=True)
            prefix = self.parameterAsString(parameters, self.PREFIX, context) or "stats_geoplateforme"
            written += csv_exporter.export_all_csv(folder, prefix, export)
            outputs[self.FOLDER] = folder
        if not written:
            feedback.pushInfo("Aucun fichier demandé : choisissez un classeur ou un dossier CSV.")
        for name in written:
            feedback.pushInfo(f"Écrit : {name}")
        outputs[FILES] = "\n".join(written)
        return outputs


class ExportDatastores(common.Algorithm):
    LIST = "LISTE"
    STORAGE = "STOCKAGE"
    SERVICES = "SERVICES"
    FOLDER = "DOSSIER_CSV"
    PREFIX = "PREFIXE"

    def name(self):
        return "exporter_entrepots"

    def displayName(self):
        return "Exporter les entrepôts (CSV)"

    def shortHelpString(self):
        return "Écrit en CSV le stockage et les services, à partir des tables de « Lister les entrepôts »."

    def initAlgorithm(self, config=None):
        for name, label in ((self.LIST, "Entrepôts"), (self.STORAGE, "Stockage"), (self.SERVICES, "Services")):
            self.addParameter(QgsProcessingParameterFeatureSource(name, label, types=[QgsProcessing.TypeVector]))
        self.addParameter(QgsProcessingParameterFolderDestination(self.FOLDER, "Dossier des fichiers CSV"))
        self.addParameter(QgsProcessingParameterString(
            self.PREFIX, "Début du nom des fichiers", defaultValue="stats_geoplateforme_datastores"))
        self.addOutput(QgsProcessingOutputString(FILES, "Fichiers écrits"))

    def process(self, parameters, context, feedback):
        infos = tables.infos_from_rows(*(
            common.read_table(self, parameters, name, context) for name in (self.LIST, self.STORAGE, self.SERVICES)))
        folder = self.parameterAsString(parameters, self.FOLDER, context)
        Path(folder).mkdir(parents=True, exist_ok=True)
        prefix = self.parameterAsString(parameters, self.PREFIX, context) or "stats_geoplateforme_datastores"
        written = datastore_csv_exporter.export_datastore_info_csv(folder, prefix, infos)
        for name in written:
            feedback.pushInfo(f"Écrit : {name}")
        return {self.FOLDER: folder, FILES: "\n".join(written)}
