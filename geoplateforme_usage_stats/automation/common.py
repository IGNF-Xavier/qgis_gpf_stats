"""Shared by the algorithms and by those who run them (the window's background
tasks and exports): connection, progress, and tables as QGIS layers."""
from __future__ import annotations

from typing import NamedTuple

from qgis.core import (
    Qgis,
    QgsApplication,
    QgsCoordinateReferenceSystem,
    QgsFeature,
    QgsFeatureSink,
    QgsField,
    QgsFields,
    QgsProcessingAlgorithm,
    QgsProcessingContext,
    QgsProcessingException,
    QgsProcessingFeedback,
    QgsProcessingParameterDefinition,
    QgsVectorLayer,
)
from qgis.PyQt.QtCore import QMetaType, QVariant

from ..net.api_client import ApiClient, ApiError
from ..net.progress import OperationCancelled, ProgressEvent
from ..net.qgis_transport import QgsTransport
from ..ui import settings_store

PROVIDER = "geoplateforme_stats"


def make_client() -> ApiClient:
    """The connection is the one chosen in the plugin, so that no identifier of
    it is ever written in a model. Replaced by tests and demonstrations."""
    authcfg = settings_store.get_authcfg()
    if not authcfg or authcfg not in QgsApplication.authManager().availableAuthMethodConfigs():
        raise QgsProcessingException(
            "Aucune connexion Géoplateforme : ouvrez le menu du plugin et choisissez « Configurer OAuth2… »."
        )
    return ApiClient(QgsTransport(authcfg))


class Feedback(QgsProcessingFeedback):
    """Hands the plugin's progress events and the HTTP status of a failure to
    whoever runs an algorithm."""

    def __init__(self, on_event=None):
        super().__init__(False)
        self.on_event = on_event
        self.http_status = 0


class Algorithm(QgsProcessingAlgorithm):
    """Subclasses implement ``process``; API errors become Processing errors."""

    def createInstance(self):
        return type(self)()

    def add_advanced(self, parameter: QgsProcessingParameterDefinition) -> None:
        parameter.setFlags(parameter.flags() | Qgis.ProcessingParameterFlag.Advanced)
        self.addParameter(parameter)

    def processAlgorithm(self, parameters, context, feedback):
        try:
            return self.process(parameters, context, feedback)
        except OperationCancelled:
            return {}
        except ApiError as exc:
            if isinstance(feedback, Feedback):
                feedback.http_status = exc.status
            raise QgsProcessingException(exc.message) from exc
        except ValueError as exc:
            raise QgsProcessingException(str(exc)) from exc

    def process(self, parameters, context, feedback) -> dict:
        raise NotImplementedError


def progress_to(feedback):
    def report(event: ProgressEvent) -> None:
        if isinstance(feedback, Feedback) and feedback.on_event:
            feedback.on_event(event)
            return
        if event.total:
            feedback.setProgress(min(100.0, 100.0 * event.current / event.total))
        feedback.pushInfo(event.message)

    return report


# -- tables -------------------------------------------------------------------
class Table(NamedTuple):
    columns: tuple  # (name, "text" | "number"), see core/tables.py
    rows: list


def table_fields(columns) -> QgsFields:
    result = QgsFields()
    for name, kind in columns:
        result.append(QgsField(name, QMetaType.Type.LongLong if kind == "number" else QMetaType.Type.QString))
    return result


def _feature(fields: QgsFields, columns, row: dict) -> QgsFeature:
    feature = QgsFeature(fields)
    feature.setAttributes([row.get(name) for name, _ in columns])
    return feature


def rows_of(source) -> list[dict]:
    names = source.fields().names()
    rows = []
    for feature in source.getFeatures():
        values = ((name, feature[name]) for name in names)
        rows.append({name: None if isinstance(value, QVariant) and value.isNull() else value
                     for name, value in values})
    return rows


def memory_table(table: Table) -> QgsVectorLayer:
    layer = QgsVectorLayer("NoGeometry", "table", "memory")
    fields = table_fields(table.columns)
    layer.dataProvider().addAttributes(list(fields))
    layer.updateFields()
    layer.dataProvider().addFeatures([_feature(layer.fields(), table.columns, row) for row in table.rows])
    return layer


def read_table(algorithm, parameters, name, context) -> list[dict]:
    """Rows of the table input ``name``; empty if this optional input is not set."""
    if parameters.get(name) in (None, ""):
        return []
    source = algorithm.parameterAsSource(parameters, name, context)
    if source is None:
        raise QgsProcessingException(algorithm.invalidSourceError(parameters, name))
    return rows_of(source)


def write_table(algorithm, parameters, name, context, columns, rows, outputs: dict) -> None:
    """Writes ``rows`` to the table output ``name`` when it is asked for."""
    if parameters.get(name) is None:
        return
    fields = table_fields(columns)
    sink, destination = algorithm.parameterAsSink(
        parameters, name, context, fields, Qgis.WkbType.NoGeometry, QgsCoordinateReferenceSystem()
    )
    if sink is None:
        raise QgsProcessingException(algorithm.invalidSinkError(parameters, name))
    for row in rows:
        if not sink.addFeature(_feature(fields, columns, row), QgsFeatureSink.Flag.FastInsert):
            raise QgsProcessingException(f"Écriture impossible dans la table « {name} ».")
    outputs[name] = destination


def run(algorithm_id: str, parameters: dict, tables=(), feedback=None) -> tuple[dict, dict]:
    """Runs one of the plugin's algorithms in the current thread. ``parameters``
    may hold :class:`Table` inputs; returns the outputs and the rows of each
    table output named in ``tables``."""
    algorithm = QgsApplication.processingRegistry().createAlgorithmById(f"{PROVIDER}:{algorithm_id}")
    if algorithm is None:
        raise QgsProcessingException(f"Algorithme « {algorithm_id} » non chargé : réactivez le plugin.")
    feedback = feedback or QgsProcessingFeedback()
    context = QgsProcessingContext()
    values = {name: memory_table(value) if isinstance(value, Table) else value for name, value in parameters.items()}
    values.update({name: "memory:" for name in tables})
    outputs, _ = algorithm.run(values, context, feedback, {}, False)
    if feedback.isCanceled():
        raise OperationCancelled()
    return outputs, {name: rows_of(context.takeResultLayer(outputs[name])) for name in tables}
