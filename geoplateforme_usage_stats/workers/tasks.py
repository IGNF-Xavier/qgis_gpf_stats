"""Background ``QgsTask`` workers: the UI thread is never blocked on network
I/O. They hold no logic of their own: each one runs the plugin's Processing
algorithms and turns their tables into the objects the window shows. Results
go back to the main thread through Qt signals, emitted from ``finished()``.
"""
from __future__ import annotations

from typing import Iterable

from qgis.core import QgsProcessingException, QgsTask
from qgis.PyQt.QtCore import QElapsedTimer, pyqtSignal

from ..automation import common
from ..core import automation, tables
from ..core.cache_service import now_iso
from ..core.models import Catalog, CatalogItem, DatastoreRef
from ..net.progress import OperationCancelled, ProgressEvent
from ..net.summary_queries import SummaryContext, fetch_context


class _AlgorithmTask(QgsTask):
    stepProgress = pyqtSignal(object, float)
    failed = pyqtSignal(str, int)  # message, http_status (0 if not an HTTP error)
    cancelled_message = "Annulé par l'utilisateur."

    def __init__(self, description: str) -> None:
        super().__init__(description, QgsTask.Flag.CanCancel)
        self._feedback = common.Feedback(self._on_progress)
        self._error = ""
        self._timer = QElapsedTimer()

    def cancel(self) -> None:
        self._feedback.cancel()
        super().cancel()

    def run(self) -> bool:
        self._timer.start()
        try:
            self._work()
            return True
        except OperationCancelled:
            return False
        except Exception as exc:  # noqa: BLE001 - surfaced to the UI via `failed`
            self._error = str(exc)
            return False

    def _work(self) -> None:
        raise NotImplementedError

    def _deliver(self) -> None:
        raise NotImplementedError

    def _algorithm(self, algorithm_id: str, parameters: dict, outputs=()) -> dict:
        """Rows of each table output of the algorithm."""
        return common.run(algorithm_id, parameters, outputs, self._feedback)[1]

    def _on_progress(self, event: ProgressEvent) -> None:
        elapsed = self._timer.elapsed() / 1000.0
        if event.total:
            self.setProgress(min(100.0, 100.0 * event.current / event.total))
        self.stepProgress.emit(event, elapsed)

    def finished(self, result: bool) -> None:
        if result:
            self._deliver()
        elif self._error:
            self.failed.emit(self._error, self._feedback.http_status)
        else:
            self.failed.emit(self.cancelled_message, 0)


class CatalogLoadTask(_AlgorithmTask):
    loaded = pyqtSignal(object)
    cancelled_message = "Chargement annulé par l'utilisateur."

    def __init__(self, description: str = "Chargement du catalogue Géoplateforme",
                 datastore_filter: "set[str] | None" = None) -> None:
        super().__init__(description)
        self._datastore_filter = datastore_filter
        # An empty choice means « no datastore »: the producer levels, which
        # would then read every datastore, are not asked for.
        self._levels = [
            rank for rank, (kind, _) in enumerate(automation.LEVELS)
            if datastore_filter is None or datastore_filter or kind not in automation.PRODUCER_LEVELS
        ]

    def _work(self) -> None:
        rows = self._algorithm("objets", {
            "ENTREPOTS": ",".join(sorted(self._datastore_filter or ())),
            "NIVEAUX": self._levels,
        }, ("OBJETS", "ERREURS"))
        self._catalog = Catalog(
            items=[tables.item_from_row(row) for row in rows["OBJETS"]],
            errors=tables.errors_from_rows(rows["ERREURS"]), loaded_at=now_iso(), from_cache=False)

    def _deliver(self) -> None:
        self.loaded.emit(self._catalog)


class StatsQueryTask(_AlgorithmTask):
    finishedWithResults = pyqtSignal(list)
    cancelled_message = "Interrogation annulée par l'utilisateur."

    def __init__(
        self,
        items: Iterable[CatalogItem],
        requested_start: str,
        requested_end: str,
        details_requested: bool,
        description: str = "Interrogation des statistiques d'usage",
        summary_request: "tuple | None" = None,  # (reference items, previous window, period)
    ) -> None:
        super().__init__(description)
        self._items = list(items)
        self._requested_start = requested_start
        self._requested_end = requested_end
        self._details_requested = details_requested
        self._summary_request = summary_request
        self.context = SummaryContext()
        self._results = []

    def _query(self, items, start, end, details, recompose=True) -> list:
        rows = self._algorithm("statistiques", {
            "OBJETS": common.Table(tables.ITEM_COLUMNS, tables.item_rows(items)),
            "DEBUT": start, "FIN": end, "DETAILS": details,
            "AGREGATS_BRUTS": not recompose, "TOLERER_ECHECS": True,
        }, ("RESULTATS", "POINTS"))
        return tables.results_from_rows(rows["RESULTATS"], rows["POINTS"])

    def _work(self) -> None:
        self._results = self._query(self._items, self._requested_start, self._requested_end, self._details_requested)
        if self._summary_request and not any(r.http_status == 401 for r in self._results):
            references, previous_window, period = self._summary_request
            try:
                self.context = fetch_context(
                    self._query, self._results, references, previous_window, period,
                    progress_callback=self._on_progress, is_cancelled=self._feedback.isCanceled)
            except OperationCancelled:
                raise
            except Exception:  # noqa: BLE001 - the extras never discard the main results
                pass

    def _deliver(self) -> None:
        self.finishedWithResults.emit(self._results)


class ExportTask(_AlgorithmTask):
    """Writing a workbook or many CSV files takes a while: not on the UI thread."""

    written = pyqtSignal(list)  # files
    cancelled_message = "Export annulé par l'utilisateur."

    def __init__(self, algorithm_id: str, parameters: dict, description: str = "Export des statistiques") -> None:
        super().__init__(description)
        self._algorithm_id = algorithm_id
        self._parameters = parameters
        self._files: list = []

    def _work(self) -> None:
        outputs = common.run(self._algorithm_id, self._parameters, (), self._feedback)[0]
        self._files = outputs["FICHIERS"].splitlines()

    def _deliver(self) -> None:
        self.written.emit(self._files)


class DatastoreListTask(_AlgorithmTask):
    """Single, fast ``GET /users/me`` call - lets the user pick which
    datastores to load/inspect before running the much slower per-datastore
    routes (catalog load, or the Datastores tab's detail)."""

    loaded = pyqtSignal(list)

    def __init__(self, description: str = "Liste des datastores accessibles") -> None:
        super().__init__(description)
        self._refs: list[DatastoreRef] = []

    def _work(self) -> None:
        self._on_progress(ProgressEvent("connect", "Récupération de la liste des datastores accessibles…"))
        rows = self._algorithm("entrepots", {"DETAIL": False}, ("LISTE",))
        self._refs = tables.refs_from_rows(rows["LISTE"])

    def _deliver(self) -> None:
        self.loaded.emit(self._refs)


class DatastoreInfoTask(_AlgorithmTask):
    """Storage usage and endpoints of a chosen subset of datastores. Each
    datastore's failure (this route can be slow enough to time out) is
    isolated and never discards the others."""

    loaded = pyqtSignal(list, list)  # list[DatastoreInfo], list[DatastoreLoadError]

    def __init__(self, refs: Iterable[DatastoreRef], description: str = "Détail des datastores") -> None:
        super().__init__(description)
        self._ids = [ref.datastore_id for ref in refs]
        self._infos = []
        self._errors = []

    def _work(self) -> None:
        rows = self._algorithm("entrepots", {"ENTREPOTS": ",".join(self._ids), "DETAIL": True},
                               ("LISTE", "STOCKAGE", "SERVICES", "ERREURS"))
        self._infos = tables.infos_from_rows(rows["LISTE"], rows["STOCKAGE"], rows["SERVICES"])
        self._errors = tables.errors_from_rows(rows["ERREURS"])

    def _deliver(self) -> None:
        self.loaded.emit(self._infos, self._errors)
