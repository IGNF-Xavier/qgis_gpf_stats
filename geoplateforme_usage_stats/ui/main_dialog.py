"""Main plugin window: wires the core/net services, the background workers
and every panel together. This module intentionally contains no business
logic of its own: loading, querying and exporting are done by the plugin's
Processing algorithms (``automation/``), which it runs - directly for the
quick exports, through background tasks for the rest.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from qgis.core import QgsApplication
from qgis.PyQt.QtCore import QStandardPaths
from qgis.PyQt.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMessageBox,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ..automation import common
from ..core import automation, cache_service, tables
from ..core.group_service import GroupService
from ..core.models import COMMUNITY, ENDPOINT, KEY_ACCESS, PRODUCER_PERMISSION, USER_KEY, DatastoreRef
from ..core.period_service import PeriodValidationError, parse_iso
from ..core.summary_service import build_summary, previous_range, reference_items, scopes_present, view_range
from ..workers.tasks import CatalogLoadTask, DatastoreInfoTask, DatastoreListTask, StatsQueryTask
from . import settings_store
from .dashboard_widget import DashboardWidget
from .datastore_info_tab import DatastoreInfoTab
from .datastore_selection_dialog import DatastoreSelectionDialog
from .dual_selector import DualSelector
from .glossary_dialog import GlossaryDialog
from .group_editor import GroupEditor
from .period_panel import PeriodPanel
from .producer_tree_selector import ProducerTreeSelector
from .progress_dialog import ProgressDialog
from .settings_dialog import SettingsDialog
from .summary_widget import SummaryWidget

CACHE_MAX_AGE_SECONDS = 6 * 3600


def _documents() -> str:
    """Without a starting folder the dialogs open in QGIS's install directory."""
    return QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation)


def _export_name() -> str:
    return f"stats_geoplateforme_{datetime.now():%Y-%m-%d}"


@dataclass
class _GroupEntry:
    """Duck-typed like a CatalogItem so it can share the DualSelector with
    real API objects, while staying visually distinct (section 2.4)."""

    kind: str
    label: str
    item_id: str
    group_id: str
    datastore_name: str = ""
    service_type: str = "Groupe utilisateur (local)"
    stats_path: str = ""


class MainDialog(QDialog):
    def __init__(self, iface, parent=None):
        super().__init__(parent)
        self.iface = iface
        self.group_service = GroupService(settings_store.QgsGroupStore())
        self.groups = self.group_service.load()
        self.cache_store = cache_service.FileCacheStore(settings_store.cache_directory())
        self.catalog = None
        self.results = []
        self.period_config = None
        self._active_task = None
        self._active_dialog = None

        self.setWindowTitle("Statistiques analytiques Géoplateforme 7.7.0")
        self.resize(1500, 980)
        root = QVBoxLayout(self)

        top = QHBoxLayout()
        self.btn_refresh = QPushButton("Actualiser depuis l'API")
        self.btn_use_cache = QPushButton("Utiliser le cache")
        self.btn_clear_cache = QPushButton("Vider le cache")
        self.btn_groups = QPushButton("Composer les groupes…")
        self.btn_groups.setEnabled(False)
        for button, slot in (
            (self.btn_refresh, self._load_from_api),
            (self.btn_use_cache, self._load_from_cache),
            (self.btn_clear_cache, self._clear_cache),
            (self.btn_groups, self._open_group_editor),
        ):
            button.clicked.connect(slot)
            top.addWidget(button)
        top.addStretch()
        root.addLayout(top)

        producer_filters = QHBoxLayout()
        self.hide_unused_endpoints = QCheckBox("Masquer les endpoints sans offre raccordée (usage = 0)")
        self.hide_unused_endpoints.setToolTip(
            "Un datastore peut avoir une dizaine d'endpoints (un par service technique : WMTS, "
            "WFS, CSW, téléchargement…) même quand peu d'offres y sont réellement raccordées. "
            "Cochez pour ne garder que les endpoints avec au moins une offre active."
        )
        self.hide_unused_endpoints.toggled.connect(self._refresh_producer_selector)
        producer_filters.addWidget(self.hide_unused_endpoints)
        producer_filters.addStretch()
        root.addLayout(producer_filters)

        self.tabs = QTabWidget()
        self.consumer_selector = DualSelector("Ma consommation, clés et permissions disponibles", "Éléments sélectionnés")
        self.producer_selector = ProducerTreeSelector("Objets producteur et groupes disponibles", "Objets producteur et groupes sélectionnés")
        self.dashboard = DashboardWidget()
        self.datastore_info_tab = DatastoreInfoTab()
        self.datastore_info_tab.refreshListRequested.connect(self._refresh_datastore_list)
        self.datastore_info_tab.detailRequested.connect(self._load_datastore_detail)
        self.datastore_info_tab.exportRequested.connect(self._export_datastore_info)
        self.tabs.addTab(self.consumer_selector, "Consommateur")
        self.tabs.addTab(self.producer_selector, "Producteur")
        self.summary = SummaryWidget()
        self.summary.viewRequested.connect(self._show_view)
        self.summary.otherPeriodRequested.connect(lambda: self.tabs.setCurrentWidget(self.producer_selector))
        self.summary.exportRequested.connect(self._export_xlsx)
        self.summary.scopeRequested.connect(self._show_summary)
        self._summary_inputs = None
        self._selection_scope = "consumer"  # of the selection tab visited last
        self.dashboard_tabs = QTabWidget()
        self.dashboard_tabs.addTab(self.summary, "Synthèse")
        self.dashboard_tabs.addTab(self.dashboard, "Détails")
        self.dashboard_tabs.currentChanged.connect(
            lambda _index: self._update_context_panels_visibility(self.tabs.currentIndex())
        )
        self.tabs.addTab(self.dashboard_tabs, "Dashboard")
        self.tabs.addTab(self.datastore_info_tab, "Datastores")
        self.tabs.currentChanged.connect(self._update_context_panels_visibility)
        self.tabs.currentChanged.connect(self._remember_selection_scope)
        root.addWidget(self.tabs, 1)

        # The period only drives a query launched from Consommateur/Producteur ;
        # Dashboard only shows results already fetched, and Datastores has
        # nothing to do with a time period at all, so the panel (and its
        # "Interroger la sélection" button) would be pure clutter there.
        self.period_panel = PeriodPanel()
        self.period_panel.runRequested.connect(lambda: self._run_query())
        self.btn_run = self.period_panel.run_button
        root.addWidget(self.period_panel)

        # Same reasoning for the query-results exports: they export
        # self.results (a stats query), which the Datastores tab has nothing
        # to do with - it gets its own dedicated export instead.
        exports = QHBoxLayout()
        self.btn_export_csv = QPushButton("Exporter CSV…")
        self.btn_export_xlsx = QPushButton("Exporter XLSX analytique…")
        self.btn_export_csv.clicked.connect(self._export_csv)
        self.btn_export_xlsx.clicked.connect(self._export_xlsx)
        exports.addWidget(self.btn_export_csv)
        exports.addWidget(self.btn_export_xlsx)
        exports.addStretch()
        self.exports_widget = QWidget()
        self.exports_widget.setLayout(exports)
        root.addWidget(self.exports_widget)
        self._update_context_panels_visibility(self.tabs.currentIndex())

        self.status_label = QLabel(
            "Chargez les droits (API ou cache), composez éventuellement des groupes, "
            "sélectionnez des objets puis interrogez la période souhaitée."
        )
        self.status_label.setWordWrap(True)
        root.addWidget(self.status_label)

        settings_button = QPushButton("Configurer OAuth2…")
        settings_button.clicked.connect(self._open_settings)
        glossary_button = QPushButton("Glossaire / Aide…")
        glossary_button.clicked.connect(self._open_glossary)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        bottom = QHBoxLayout()
        bottom.addWidget(settings_button)
        bottom.addWidget(glossary_button)
        bottom.addStretch()
        bottom.addWidget(buttons)
        root.addLayout(bottom)
        self._glossary_dialog = None

        cached = cache_service.load_catalog(self.cache_store)
        if cached is not None:
            stale_note = " (peut être obsolète)" if cache_service.is_stale(cached.loaded_at, CACHE_MAX_AGE_SECONDS) else ""
            self.status_label.setText(
                f"Un cache local du {cached.loaded_at} est disponible{stale_note}. Cliquez « Utiliser le cache » "
                "pour le charger sans réseau, ou « Actualiser depuis l'API » pour vérifier l'authentification et "
                "repartir à jour. Le cache n'est jamais chargé automatiquement, pour ne pas masquer un jeton expiré."
            )

    # -- catalog loading --------------------------------------------------
    def _connected(self) -> bool:
        """Checks the connection before starting anything, with a way to fix it."""
        authcfg = settings_store.get_authcfg()
        if authcfg and authcfg not in QgsApplication.authManager().availableAuthMethodConfigs():
            QMessageBox.warning(
                self, "Authentification",
                f"La configuration OAuth2 enregistrée ({authcfg}) n'existe plus dans QGIS (supprimée ou "
                "recréée). Choisissez-en une autre.",
            )
            self._open_settings()
            authcfg = settings_store.get_authcfg()
            if authcfg not in QgsApplication.authManager().availableAuthMethodConfigs():
                return False
        if not authcfg:
            QMessageBox.warning(self, "Authentification", "Configurez d'abord une configuration OAuth2 (bouton « Configurer OAuth2… »).")
            return False
        return True

    def _busy_buttons(self) -> tuple:
        return (
            self.btn_refresh,
            self.btn_use_cache,
            self.btn_clear_cache,
            self.btn_run,
            self.btn_groups,
            self.datastore_info_tab.btn_refresh_list,
            self.datastore_info_tab.btn_load_detail,
        )

    def _set_busy(self, busy: bool) -> None:
        for button in self._busy_buttons():
            button.setEnabled(not busy)
        if not busy:
            self.btn_groups.setEnabled(bool(self.catalog and self.catalog.offerings()))

    def _start_task(self, task, dialog) -> None:
        self._active_task = task
        self._active_dialog = dialog
        self._set_busy(True)
        QgsApplication.taskManager().addTask(task)
        dialog.show()

    def _finish_task(self) -> None:
        self._active_task = None
        self._active_dialog = None
        self._set_busy(False)

    def _show_operation_error(self, title: str, message: str, status: int = 0) -> None:
        """A plain error box for most failures; for 401/403 (dead or invalid
        OAuth2 token) a one-click path back to « Configurer OAuth2… », since
        a generic error message left the user with no obvious way back in."""
        if status not in (401, 403):
            QMessageBox.critical(self, title, message)
            return
        box = QMessageBox(QMessageBox.Icon.Critical, title, message, parent=self)
        box.setInformativeText(
            "Votre authentification OAuth2 semble expirée ou invalide. Reconfigurez-la, ou "
            "réautorisez-la depuis les paramètres d'authentification de QGIS (icône crayon)."
        )
        open_settings_button = box.addButton("Configurer OAuth2…", QMessageBox.ButtonRole.ActionRole)
        box.addButton(QMessageBox.StandardButton.Close)
        box.exec()
        if box.clickedButton() is open_settings_button:
            self._open_settings()

    def _load_from_api(self) -> None:
        """Section 3: picking the datastores to reload happens before the
        (slow, per-datastore) catalog load itself - an account in many
        communities would otherwise be forced through a full reload every
        time."""
        if self._active_task is not None:
            QMessageBox.information(
                self, "Opération en cours",
                "Une opération est déjà en cours ; patientez ou annulez-la avant d'en lancer une autre.",
            )
            return
        if not self._connected():
            return

        list_task = DatastoreListTask()
        list_dialog = ProgressDialog("Liste des datastores accessibles", list_task, self)

        def on_list_loaded(refs):
            self._finish_task()
            list_dialog.accept()
            if not refs:
                QMessageBox.information(self, "Datastores", "Aucun datastore accessible sur ce compte.")
                return
            selection = DatastoreSelectionDialog(refs, settings_store.get_selected_datastore_ids(), self)
            if selection.exec() != QDialog.DialogCode.Accepted:
                return
            selected_ids = selection.selected_ids()
            if not selected_ids:
                QMessageBox.information(self, "Datastores", "Sélectionnez au moins un datastore à actualiser.")
                return
            settings_store.set_selected_datastore_ids(selected_ids)
            self._start_catalog_load(selected_ids)

        def on_list_failed(message, status):
            self._finish_task()
            list_dialog.reject()
            self._show_operation_error("Liste des datastores", message, status)

        list_task.loaded.connect(on_list_loaded)
        list_task.failed.connect(on_list_failed)
        self._start_task(list_task, list_dialog)

    def _start_catalog_load(self, datastore_filter: set) -> None:
        task = CatalogLoadTask(datastore_filter=datastore_filter)
        dialog = ProgressDialog("Chargement du catalogue Géoplateforme", task, self)

        def on_loaded(catalog):
            self._finish_task()
            dialog.accept()
            cache_service.save_catalog(self.cache_store, catalog)
            self._apply_catalog(catalog)

        def on_failed(message, status):
            self._finish_task()
            dialog.reject()
            self._show_operation_error("Chargement du catalogue", message, status)

        task.loaded.connect(on_loaded)
        task.failed.connect(on_failed)
        self._start_task(task, dialog)

    # -- datastores tab ---------------------------------------------------
    def _refresh_datastore_list(self) -> None:
        if self._active_task is not None:
            QMessageBox.information(
                self, "Opération en cours",
                "Une opération est déjà en cours ; patientez ou annulez-la avant d'en lancer une autre.",
            )
            return
        if not self._connected():
            return

        task = DatastoreListTask()
        dialog = ProgressDialog("Liste des datastores accessibles", task, self)

        def on_loaded(refs):
            self._finish_task()
            dialog.accept()
            self.datastore_info_tab.set_datastore_refs(refs)

        def on_failed(message, status):
            self._finish_task()
            dialog.reject()
            self._show_operation_error("Liste des datastores", message, status)

        task.loaded.connect(on_loaded)
        task.failed.connect(on_failed)
        self._start_task(task, dialog)

    def _load_datastore_detail(self, refs: list) -> None:
        if self._active_task is not None:
            QMessageBox.information(
                self, "Opération en cours",
                "Une opération est déjà en cours ; patientez ou annulez-la avant d'en lancer une autre.",
            )
            return
        if not self._connected():
            return

        task = DatastoreInfoTask(refs)
        dialog = ProgressDialog("Détail des datastores", task, self)

        def on_loaded(infos, errors):
            self._finish_task()
            dialog.accept()
            self.datastore_info_tab.apply_datastore_infos(infos, errors)
            if errors:
                details = "\n".join(f"- {e.datastore_name} : {e.message}" for e in errors)
                QMessageBox.warning(self, "Chargement partiel", f"Certains datastores n'ont pas pu être chargés :\n{details}")

        def on_failed(message, status):
            self._finish_task()
            dialog.reject()
            self._show_operation_error("Détail des datastores", message, status)

        task.loaded.connect(on_loaded)
        task.failed.connect(on_failed)
        self._start_task(task, dialog)

    def _load_from_cache(self) -> None:
        catalog = cache_service.load_catalog(self.cache_store)
        if catalog is None:
            QMessageBox.information(self, "Cache", "Aucun cache local disponible : utilisez « Actualiser depuis l'API ».")
            return
        if cache_service.is_stale(catalog.loaded_at, CACHE_MAX_AGE_SECONDS):
            if QMessageBox.question(
                self, "Cache",
                f"Le cache local date du {catalog.loaded_at} et peut être obsolète. L'utiliser quand même ?",
            ) != QMessageBox.StandardButton.Yes:
                return
        self._apply_catalog(catalog)

    def _clear_cache(self) -> None:
        cache_service.clear(self.cache_store)
        QMessageBox.information(self, "Cache", "Le cache local a été vidé.")

    def _apply_catalog(self, catalog) -> None:
        self.catalog = catalog
        self.consumer_selector.set_available(catalog.by_scope("consumer"))
        self._refresh_producer_selector()
        self.btn_groups.setEnabled(bool(catalog.offerings()))

        message = (
            f"{len(catalog.items)} objet(s) chargé(s) "
            f"({len(catalog.offerings())} offering(s), "
            f"{sum(1 for i in catalog.items if i.kind == ENDPOINT)} endpoint(s), "
            f"{sum(1 for i in catalog.items if i.kind == PRODUCER_PERMISSION)} permission(s) producteur, "
            f"{sum(1 for i in catalog.items if i.kind == COMMUNITY)} communauté(s), "
            f"{sum(1 for i in catalog.items if i.kind == USER_KEY)} clé(s), "
            f"{sum(1 for i in catalog.items if i.kind == KEY_ACCESS)} accès)"
            f"{' — chargé depuis le cache' if catalog.from_cache else ''}."
        )
        if catalog.errors:
            message += f" {len(catalog.errors)} erreur(s) de chargement partiel."
        self.status_label.setText(message)
        if catalog.errors:
            details = "\n".join(f"- {e.datastore_name} ({e.stage}) : {e.message}" for e in catalog.errors)
            QMessageBox.warning(self, "Chargement partiel", f"Le chargement a rencontré des erreurs :\n{details}")

    def _producer_entries(self) -> list:
        entries = list(self.catalog.by_scope("producer")) if self.catalog else []
        if self.hide_unused_endpoints.isChecked():
            entries = [e for e in entries if e.kind != ENDPOINT or e.endpoint_use > 0]
        entries += [
            _GroupEntry(
                kind="user_group",
                label=f"{group.name} ({len(group.offering_ids)} offre(s))",
                item_id=f"group:{group.group_id}",
                group_id=group.group_id,
            )
            for group in self.groups
        ]
        return entries

    def _refresh_producer_selector(self) -> None:
        groups_by_id = {group.group_id: group for group in self.groups}
        self.producer_selector.set_available(self._producer_entries(), groups_by_id)

    def _update_context_panels_visibility(self, index: int) -> None:
        current = self.tabs.widget(index)
        self.period_panel.setVisible(current in (self.consumer_selector, self.producer_selector))
        # The Synthèse has its own export button.
        on_summary = current is self.dashboard_tabs and self.dashboard_tabs.currentWidget() is self.summary
        self.exports_widget.setVisible(current is not self.datastore_info_tab and not on_summary)

    # -- groups -------------------------------------------------------------
    def _open_group_editor(self) -> None:
        if not self.catalog or not self.catalog.offerings():
            QMessageBox.information(
                self, "Composer les groupes",
                "Chargez d'abord le catalogue producteur : aucun offering n'est disponible pour composer un groupe.",
            )
            return
        dialog = GroupEditor(self.groups, self.catalog.offerings(), self.group_service, self)
        if dialog.exec():
            self.groups = dialog.groups
            self.group_service.save(self.groups)
            self._refresh_producer_selector()

    # -- query ----------------------------------------------------------
    def _selected_items(self) -> list:
        offerings_by_id = {item.offering_id: item for item in self.catalog.offerings()} if self.catalog else {}
        groups_by_id = {group.group_id: group for group in self.groups}
        selected = self.consumer_selector.selected_items() + self.producer_selector.selected_items()

        expanded = []
        seen_paths = set()
        for entry in selected:
            if getattr(entry, "kind", "") == "user_group":
                group = groups_by_id.get(entry.group_id)
                members = [offerings_by_id[oid] for oid in (group.offering_ids if group else []) if oid in offerings_by_id]
            else:
                members = [entry]
            for member in members:
                if member.stats_path and member.stats_path not in seen_paths:
                    seen_paths.add(member.stats_path)
                    expanded.append(member)
        return expanded

    def _remember_selection_scope(self, index: int) -> None:
        current = self.tabs.widget(index)
        if current is self.consumer_selector:
            self._selection_scope = "consumer"
        elif current is self.producer_selector:
            self._selection_scope = "producer"

    def _show_summary(self, scope: str) -> None:
        """Synthèse of one scope of the last query, without querying again."""
        if self._summary_inputs is None:
            return
        results, context, config, catalog_items, view, offset = self._summary_inputs
        available = scopes_present(results)
        if scope not in available:
            scope = available[0] if available else scope
        producer = scope == "producer"
        summary = build_summary(
            [r for r in results if r.item.scope == scope],
            context.references if producer else [], context.previous,
            context.rollups if producer else {}, config, catalog_items, view,
        )
        self.summary.set_scopes(available, scope)
        self.summary.set_summary(summary, config, view, offset)

    def _show_view(self, view: str, offset: int) -> None:
        """Week / month / quarter / year buttons of the Synthèse."""
        self.period_panel.set_range(*view_range(view, offset, datetime.now(timezone.utc)))
        self._run_query(view, offset)

    def _run_query(self, view: "str | None" = None, offset: int = -1) -> None:
        if self._active_task is not None:
            QMessageBox.information(
                self, "Opération en cours",
                "Une opération est déjà en cours ; patientez ou annulez-la avant d'en lancer une autre.",
            )
            return
        try:
            config = self.period_panel.build_config()
        except PeriodValidationError as exc:
            QMessageBox.warning(self, "Période", str(exc))
            return

        items = self._selected_items()
        if not items:
            QMessageBox.warning(self, "Sélection", "Ajoutez au moins un objet dans la liste des éléments sélectionnés.")
            return

        if not self._connected():
            return

        catalog_items = self.catalog.items if self.catalog else []
        window = previous_range(
            parse_iso(config.requested_start), parse_iso(config.requested_end), view, offset, datetime.now(timezone.utc)
        )
        task = StatsQueryTask(
            items, config.requested_start, config.requested_end, config.details_requested,
            summary_request=(reference_items(items, catalog_items), window, config),
        )
        dialog = ProgressDialog("Interrogation des statistiques d'usage", task, self)

        def on_finished(results):
            self._finish_task()
            dialog.accept()
            # 403 is a per-object refusal (e.g. a community you cannot read), not a dead token.
            auth_failures = [r for r in results if r.http_status == 401]
            if results and len(auth_failures) == len(results):
                self._show_operation_error(
                    "Interrogation", f"Les {len(results)} objet(s) interrogé(s) ont échoué : {auth_failures[0].message}",
                    auth_failures[0].http_status,
                )
                return
            self.results = results
            self.period_config = config
            self.dashboard.set_data(self.results, self.groups, self.period_config)
            context = task.context
            self._summary_inputs = (results, context, config, catalog_items, view, offset)
            self._show_summary(self._selection_scope)
            self.tabs.setCurrentWidget(self.dashboard_tabs)
            missing = sum(1 for r in self.results if r.status == "with_usage" and not r.points and config.details_requested)
            self.status_label.setText(
                f"Période {config.duration_days} jour(s) · {len(self.results)} réponse(s) obtenue(s) "
                f"sur {len(items)} objet(s) interrogé(s) · {missing} sans détail temporel exploitable."
            )

        def on_failed(message, status):
            self._finish_task()
            dialog.reject()
            self._show_operation_error("Interrogation", message, status)

        task.finishedWithResults.connect(on_finished)
        task.failed.connect(on_failed)
        self._start_task(task, dialog)

    # -- exports --------------------------------------------------------
    def _export_results(self, **destination) -> list:
        """Runs the export algorithm on the last query; returns the files written."""
        grains = [key for key, _ in automation.GRAINS]
        outputs, _ = common.run("exporter", {
            "RESULTATS": common.Table(tables.RESULT_COLUMNS, tables.result_rows(self.results, self.period_config)),
            "POINTS": common.Table(tables.POINT_COLUMNS, tables.point_rows(self.results)),
            "ERREURS": common.Table(tables.ERROR_COLUMNS,
                                    tables.error_rows(self.catalog.errors if self.catalog else [])),
            "PAS": grains.index(self.period_config.analysis_grain),
            **destination,
        })
        return outputs["FICHIERS"].splitlines()

    def _export_csv(self) -> None:
        if not self.results:
            QMessageBox.information(self, "Export", "Interrogez d'abord une sélection.")
            return
        directory = QFileDialog.getExistingDirectory(self, "Choisir le dossier d'export CSV", _documents())
        if not directory:
            return
        base_name, ok = QInputDialog.getText(self, "Export CSV", "Préfixe des fichiers :", text=_export_name())
        if not ok or not base_name.strip():
            return
        try:
            written = self._export_results(DOSSIER_CSV=directory, PREFIXE=base_name.strip())
        except Exception as exc:  # noqa: BLE001 - surfaced to the user, not swallowed
            QMessageBox.critical(self, "Export CSV", str(exc))
            return
        QMessageBox.information(self, "Export CSV", "Fichiers écrits :\n" + "\n".join(Path(p).name for p in written))

    def _export_xlsx(self) -> None:
        if not self.results:
            QMessageBox.information(self, "Export", "Interrogez d'abord une sélection.")
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Exporter l'analyse XLSX", str(Path(_documents()) / f"{_export_name()}.xlsx"), "Excel (*.xlsx)"
        )
        if not path:
            return
        if not path.lower().endswith(".xlsx"):
            path += ".xlsx"
        try:
            self._export_results(XLSX=path)
        except Exception as exc:  # noqa: BLE001 - surfaced to the user, not swallowed
            QMessageBox.critical(self, "Export XLSX", str(exc))
            return
        QMessageBox.information(self, "Export XLSX", f"Classeur créé :\n{path}")

    def _export_datastore_info(self) -> None:
        infos = self.datastore_info_tab.loaded_infos()
        if not infos:
            QMessageBox.information(
                self, "Export", "Chargez d'abord le détail d'au moins un datastore (bouton « Charger le détail des datastores cochés »).",
            )
            return
        directory = QFileDialog.getExistingDirectory(self, "Choisir le dossier d'export", _documents())
        if not directory:
            return
        base_name, ok = QInputDialog.getText(self, "Export Datastores", "Préfixe des fichiers :", text="stats_geoplateforme_datastores")
        if not ok or not base_name.strip():
            return
        refs = [DatastoreRef(i.datastore_id, i.name, i.technical_name) for i in infos]
        try:
            outputs, _ = common.run("exporter_entrepots", {
                "LISTE": common.Table(tables.DATASTORE_COLUMNS, tables.datastore_rows(refs, infos)),
                "STOCKAGE": common.Table(tables.STORAGE_COLUMNS, tables.storage_rows(infos)),
                "SERVICES": common.Table(tables.SERVICE_COLUMNS, tables.service_rows(infos)),
                "DOSSIER_CSV": directory, "PREFIXE": base_name.strip(),
            })
        except Exception as exc:  # noqa: BLE001
            QMessageBox.critical(self, "Export Datastores", str(exc))
            return
        written = outputs["FICHIERS"].splitlines()
        QMessageBox.information(self, "Export Datastores", "Fichiers écrits :\n" + "\n".join(Path(p).name for p in written))

    def _open_settings(self) -> None:
        SettingsDialog(self).exec()

    def _open_glossary(self) -> None:
        if self._glossary_dialog is None:
            self._glossary_dialog = GlossaryDialog(self)
        self._glossary_dialog.show()
        self._glossary_dialog.raise_()
        self._glossary_dialog.activateWindow()
