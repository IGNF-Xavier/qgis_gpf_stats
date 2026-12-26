"""« Statistiques d'usage »: queries the objects of a table over a period. Every
statistics query of the plugin goes through this algorithm."""
from __future__ import annotations

from datetime import datetime, timezone

from qgis.core import (
    QgsProcessing,
    QgsProcessingException,
    QgsProcessingParameterBoolean,
    QgsProcessingParameterDateTime,
    QgsProcessingParameterEnum,
    QgsProcessingParameterFeatureSink,
    QgsProcessingParameterFeatureSource,
    QgsProcessingParameterString,
)

from ..core import automation, tables
from ..core.models import OFFERING, PRODUCER_PERMISSION, STATUS_ERROR, STATUS_NOT_CONNECTED
from ..core.period_service import build_period_config, parse_iso
from ..core.summary_service import ROLLUP_AGE
from ..net.stats_service import fetch_many
from . import common


class UsageStats(common.Algorithm):
    INPUT = "OBJETS"
    PERIOD = "PERIODE"
    FIRST_DAY = "PREMIER_JOUR"
    LAST_DAY = "DERNIER_JOUR"
    GRAIN = "PAS"
    START = "DEBUT"
    END = "FIN"
    DETAILS = "DETAILS"
    RAW = "AGREGATS_BRUTS"
    TOLERATE = "TOLERER_ECHECS"
    OUTPUT = "RESULTATS"
    SERIES = "SERIE"
    POINTS = "POINTS"

    def name(self):
        return "statistiques"

    def displayName(self):
        return "Statistiques d'usage"

    def shortHelpString(self):
        return (
            "Interroge les statistiques des objets d'une table produite par « Lister les objets "
            "interrogeables », filtrée ou non.\n\n"
            "Les périodes « dernière semaine », « dernier mois »… sont calculées à chaque exécution : le "
            "même réglage sert tous les mois. Les jours sont comptés en temps universel.\n\n"
            "Résultats : une ligne par objet, avec le nombre de requêtes et le volume en octets. Série : "
            "une ligne par objet et par pas de temps. Détail : les points tels que la plateforme les fournit.\n\n"
            "Les niveaux se recouvrent (un entrepôt contient ses services et ses offres) : ne les "
            "additionnez pas entre eux.\n\n"
            "Paramètres avancés : « Début » et « Fin » (ISO 8601) remplacent la période."
        )

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterFeatureSource(
            self.INPUT, "Objets à interroger", types=[QgsProcessing.TypeVector]))
        self.addParameter(QgsProcessingParameterEnum(
            self.PERIOD, "Période", options=[label for _, label in automation.PERIODS], defaultValue=1))
        for name, label in ((self.FIRST_DAY, "Premier jour (facultatif : remplace la période)"),
                            (self.LAST_DAY, "Dernier jour (facultatif : remplace la période)")):
            self.addParameter(QgsProcessingParameterDateTime(
                name, label, type=QgsProcessingParameterDateTime.Date, optional=True))
        self.addParameter(QgsProcessingParameterEnum(
            self.GRAIN, "Pas de temps de la série", options=[label for _, label in automation.GRAINS],
            defaultValue=0))
        for name, label in ((self.START, "Début (ISO 8601)"), (self.END, "Fin (ISO 8601)")):
            self.add_advanced(QgsProcessingParameterString(name, label, optional=True))
        self.add_advanced(QgsProcessingParameterBoolean(self.DETAILS, "Demander le détail temporel", True))
        self.add_advanced(QgsProcessingParameterBoolean(
            self.RAW, "Lire les agrégats journaliers tels quels", False))
        self.add_advanced(QgsProcessingParameterBoolean(
            self.TOLERATE, "Rendre la table même si toutes les interrogations échouent", False))
        self.addParameter(QgsProcessingParameterFeatureSink(
            self.OUTPUT, "Résultats par objet", type=QgsProcessing.TypeVector))
        self.addParameter(QgsProcessingParameterFeatureSink(
            self.SERIES, "Série par pas de temps", type=QgsProcessing.TypeVector, optional=True))
        self.addParameter(QgsProcessingParameterFeatureSink(
            self.POINTS, "Détail fourni par la plateforme", type=QgsProcessing.TypeVector, optional=True,
            createByDefault=False))

    def _day(self, parameters, name, context):
        if parameters.get(name) in (None, ""):
            return None
        value = self.parameterAsDateTime(parameters, name, context)
        return value.date().toPyDate() if value.isValid() else None

    def _period(self, parameters, context, now):
        exact = [self.parameterAsString(parameters, name, context) for name in (self.START, self.END)]
        if any(exact):
            start, end = (parse_iso(value) for value in exact)
            if start is None or end is None:
                raise ValueError("« Début » et « Fin » doivent être deux dates ISO 8601.")
            key = "custom"
        else:
            first = self._day(parameters, self.FIRST_DAY, context)
            last = self._day(parameters, self.LAST_DAY, context)
            key = automation.effective_period(
                automation.PERIODS[self.parameterAsEnum(parameters, self.PERIOD, context)][0], first, last)
            start, end = automation.period_range(key, now, first, last)
        grain = automation.GRAINS[self.parameterAsEnum(parameters, self.GRAIN, context)][0]
        details = self.parameterAsBool(parameters, self.DETAILS, context)
        return build_period_config(key, start, end, details, grain, now), start

    def process(self, parameters, context, feedback):
        items = {}
        for row in common.read_table(self, parameters, self.INPUT, context):
            item = tables.item_from_row(row)
            items[item.item_id] = item
        if not items:
            raise QgsProcessingException("La table des objets est vide : aucun objet à interroger pour les niveaux choisis. Les trois "
                "premiers niveaux supposent l'accès à un entrepôt ; pour votre propre usage, choisissez "
                "« Ma consommation (total) ».")
        now = datetime.now(timezone.utc)
        config, start = self._period(parameters, context, now)
        feedback.pushInfo(f"Période : du {config.requested_start} au {config.requested_end} (temps universel).")

        raw = self.parameterAsBool(parameters, self.RAW, context)
        results = fetch_many(
            common.make_client(), list(items.values()), config.requested_start, config.requested_end,
            config.details_requested, progress_callback=common.progress_to(feedback),
            is_cancelled=feedback.isCanceled, recompose=not raw)
        if feedback.isCanceled():
            return {}

        failed = [r for r in results if r.status == STATUS_ERROR]
        if not self.parameterAsBool(parameters, self.TOLERATE, context):
            if failed and (len(failed) == len(results) or any(r.http_status == 401 for r in failed)):
                raise QgsProcessingException(f"Interrogation impossible : {failed[0].message}")
        for result in failed:
            feedback.pushWarning(f"{result.item.label} : {result.message}")
        absent = sum(1 for r in results if r.status == STATUS_NOT_CONNECTED)
        if absent:
            feedback.pushInfo(f"{absent} objet(s) sans statistiques publiées.")
        if not raw and now - start > ROLLUP_AGE and any(
                r.item.kind in (OFFERING, PRODUCER_PERMISSION) for r in results):
            feedback.pushWarning(
                "Période de plus de 30 jours : les chiffres par offre proviennent des agrégats journaliers. "
                "Pour un total, préférez le total de l'entrepôt ou les services.")

        outputs = {}
        common.write_table(self, parameters, self.OUTPUT, context, tables.RESULT_COLUMNS,
                           tables.result_rows(results, config), outputs)
        common.write_table(self, parameters, self.SERIES, context, tables.SERIES_COLUMNS,
                           automation.series_rows(results, config.analysis_grain), outputs)
        common.write_table(self, parameters, self.POINTS, context, tables.POINT_COLUMNS,
                           tables.point_rows(results), outputs)
        return outputs
