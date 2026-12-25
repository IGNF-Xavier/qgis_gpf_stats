"""« Lister les entrepôts et leur stockage »: the Datastores tab of the window."""
from __future__ import annotations

from qgis.core import (
    QgsProcessing,
    QgsProcessingParameterBoolean,
    QgsProcessingParameterFeatureSink,
    QgsProcessingParameterString,
)

from ..core import automation, tables
from ..net.catalog_service import list_datastore_refs
from ..net.datastore_info_service import fetch_many_datastore_info
from . import common


class Datastores(common.Algorithm):
    DATASTORES = "ENTREPOTS"
    DETAIL = "DETAIL"
    OUTPUT = "LISTE"
    STORAGE = "STOCKAGE"
    SERVICES = "SERVICES"
    ERRORS = "ERREURS"

    def name(self):
        return "entrepots"

    def displayName(self):
        return "Lister les entrepôts et leur stockage"

    def shortHelpString(self):
        return (
            "Liste les entrepôts auxquels vous avez accès. Avec le détail : stockage utilisé et quota par "
            "espace, et services (endpoints) de chaque entrepôt.\n\n"
            "Le détail est lent : jusqu'à 30 secondes par entrepôt. Entrepôts : noms séparés par des "
            "virgules ; vide pour tous.\n\nLa connexion est celle choisie dans le plugin."
        )

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterString(
            self.DATASTORES, "Entrepôt(s), séparés par des virgules (vide : tous)", optional=True))
        self.addParameter(QgsProcessingParameterBoolean(self.DETAIL, "Lire le stockage et les services", True))
        self.addParameter(QgsProcessingParameterFeatureSink(
            self.OUTPUT, "Entrepôts", type=QgsProcessing.TypeVector))
        self.addParameter(QgsProcessingParameterFeatureSink(
            self.STORAGE, "Stockage", type=QgsProcessing.TypeVector, optional=True))
        self.addParameter(QgsProcessingParameterFeatureSink(
            self.SERVICES, "Services", type=QgsProcessing.TypeVector, optional=True))
        self.add_advanced(QgsProcessingParameterFeatureSink(
            self.ERRORS, "Erreurs de chargement", type=QgsProcessing.TypeVector, optional=True,
            createByDefault=False))

    def process(self, parameters, context, feedback):
        client = common.make_client()
        refs = list_datastore_refs(client, feedback.isCanceled)
        names = self.parameterAsString(parameters, self.DATASTORES, context)
        if names:
            wanted = automation.match_datastores(refs, names)
            refs = [ref for ref in refs if ref.datastore_id in wanted]
        infos, errors = [], []
        if self.parameterAsBool(parameters, self.DETAIL, context):
            infos, errors = fetch_many_datastore_info(
                client, refs, progress_callback=common.progress_to(feedback), is_cancelled=feedback.isCanceled)
        for error in errors:
            feedback.pushWarning(f"{error.datastore_name} : {error.message}")

        outputs = {}
        for name, columns, rows in (
            (self.OUTPUT, tables.DATASTORE_COLUMNS, tables.datastore_rows(refs, infos)),
            (self.STORAGE, tables.STORAGE_COLUMNS, tables.storage_rows(infos)),
            (self.SERVICES, tables.SERVICE_COLUMNS, tables.service_rows(infos)),
            (self.ERRORS, tables.ERROR_COLUMNS, tables.error_rows(errors)),
        ):
            common.write_table(self, parameters, name, context, columns, rows, outputs)
        return outputs
