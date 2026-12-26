"""« Lister les objets interrogeables »: the catalog of the window, as a table."""
from __future__ import annotations

from qgis.core import (
    QgsProcessing,
    QgsProcessingException,
    QgsProcessingParameterEnum,
    QgsProcessingParameterFeatureSink,
    QgsProcessingParameterString,
)

from ..core import automation, tables
from ..net.catalog_service import build_catalog, list_datastore_refs
from . import common


class ListObjects(common.Algorithm):
    DATASTORES = "ENTREPOTS"
    LEVELS = "NIVEAUX"
    SELECTION = "SELECTION"
    OUTPUT = "OBJETS"
    ERRORS = "ERREURS"

    def name(self):
        return "objets"

    def displayName(self):
        return "Lister les objets interrogeables"

    def shortHelpString(self):
        return (
            "Produit la table des objets dont la Géoplateforme peut donner les statistiques : entrepôts, "
            "services, offres, permissions, clés et accès.\n\n"
            "Entrepôts : noms séparés par des virgules ; vide pour tous (plus long). Le choix ne s'applique "
            "pas à votre consommation.\n\n"
            "La table se filtre avec les traitements habituels (par exemple « Extraire par expression ») "
            "avant de la donner à « Statistiques d'usage ».\n\n"
            "La connexion est celle choisie dans le plugin."
        )

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterString(
            self.DATASTORES, "Entrepôt(s), séparés par des virgules (vide : tous)", optional=True))
        self.addParameter(QgsProcessingParameterEnum(
            self.LEVELS, "Niveaux", options=[label for _, label in automation.LEVELS],
            allowMultiple=True, defaultValue=[0, 1]))
        self.add_advanced(QgsProcessingParameterString(
            self.SELECTION, "Ne garder que ces identifiants (séparés par des points-virgules)", optional=True))
        self.addParameter(QgsProcessingParameterFeatureSink(
            self.OUTPUT, "Objets interrogeables", type=QgsProcessing.TypeVector))
        self.add_advanced(QgsProcessingParameterFeatureSink(
            self.ERRORS, "Erreurs de chargement", type=QgsProcessing.TypeVector, optional=True,
            createByDefault=False))

    def process(self, parameters, context, feedback):
        levels = [automation.LEVELS[i][0] for i in self.parameterAsEnums(parameters, self.LEVELS, context)]
        if not levels:
            raise QgsProcessingException("Choisissez au moins un niveau.")
        names = self.parameterAsString(parameters, self.DATASTORES, context)
        client = common.make_client()
        wanted = set()
        if automation.PRODUCER_LEVELS.intersection(levels):
            wanted = automation.match_datastores(list_datastore_refs(client, feedback.isCanceled), names)
        catalog = build_catalog(client, progress_callback=common.progress_to(feedback),
                                is_cancelled=feedback.isCanceled, datastore_filter=wanted)
        for error in catalog.errors:
            feedback.pushWarning(f"{error.datastore_name} ({error.stage}) : {error.message}")

        items = automation.select_items(catalog.items, levels, wanted)
        chosen = {part.strip() for part in self.parameterAsString(parameters, self.SELECTION, context).split(";")
                  if part.strip()}
        if chosen:
            items = [item for item in items if item.item_id in chosen]
            absent = len(chosen - {item.item_id for item in items})
            if absent:
                feedback.pushWarning(f"{absent} objet(s) demandé(s) n'existent plus ou ne sont plus accessibles.")
        if not items:
            feedback.pushWarning("Aucun objet ne correspond à ces niveaux et à ces entrepôts.")
        feedback.pushInfo(f"{len(items)} objet(s).")
        outputs = {}
        common.write_table(self, parameters, self.OUTPUT, context, tables.ITEM_COLUMNS,
                           tables.item_rows(items), outputs)
        common.write_table(self, parameters, self.ERRORS, context, tables.ERROR_COLUMNS,
                           tables.error_rows(catalog.errors), outputs)
        return outputs
