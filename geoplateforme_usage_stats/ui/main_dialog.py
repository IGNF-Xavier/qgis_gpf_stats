"""Main plugin window: wires the core/net services, the background workers
and every panel together. This module intentionally contains no business
logic of its own: loading, querying and exporting are done by the plugin's
Processing algorithms (``automation/``), which it runs - directly for the
quick exports, through background tasks for the rest.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from qgis.core import QgsApplication, QgsSettings
from qgis.PyQt.QtCore import QStandardPaths, Qt
from qgis.PyQt.QtWidgets import (
    QCheckBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMenu,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTabWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ..automation import common, model_builder
from ..core import automation, cache_service, saved_config, tables
from ..core.group_service import GroupService
from ..core.models import COMMUNITY, ENDPOINT, KEY_ACCESS, PRODUCER_PERMISSION, USER_KEY, DatastoreRef
from ..core.period_service import PeriodValidationError, parse_iso
from ..core.summary_service import build_summary, previous_range, reference_items, scopes_present, view_range
from ..workers.tasks import CatalogLoadTask, DatastoreInfoTask, DatastoreListTask, ExportTask, StatsQueryTask
from . import settings_store
from .config_tab import ConfigBar, ConfigTab
from .dashboard_widget import DashboardWidget
from .datastore_info_tab import DatastoreInfoTab
from .datastore_selection_dialog import DatastoreSelectionDialog
from .dual_selector import DualSelector
from .glossary_dialog import GlossaryDialog
from .group_editor import GroupEditor
from .help_panel import HelpPanel
from .period_panel import PeriodPanel
from .producer_tree_selector import ProducerTreeSelector
from .progress_dialog import ProgressDialog
from .settings_dialog import SettingsDialog
from .summary_widget import SummaryWidget

CACHE_MAX_AGE_SECONDS = 6 * 3600
HELP_OPEN = "geoplateforme_usage_stats/help_open"


def _documents() -> str:
    """Without a starting folder the dialogs open in QGIS's install directory."""
    return QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation)


def model_folders() -> list:
    """Folders whose models appear in the Processing toolbox."""
    try:
        from processing.modeler.ModelerUtils import ModelerUtils

        return ModelerUtils.modelsFolders()
    except ImportError:
        return [str(Path(QgsApplication.qgisSettingsDirPath()) / "processing" / "models")]


def _when(stamp: "str | None") -> str:
    """A moment of the catalog, in the user's own time."""
    moment = parse_iso(stamp or "")
    return f"{moment.astimezone():%d/%m à %H:%M}" if moment else "date inconnue"


def _file_name(name: str) -> str:
    return "".join("_" if c in '<>:"/\\|?*' else c for c in name)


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
        self.configs = saved_config.ConfigStore(settings_store.QgsGroupStore())
        self._loaded_name = ""
        self._loaded_state = None  # the window as that configuration left it
        self.cache_store = cache_service.FileCacheStore(settings_store.cache_directory())
        self.catalog = None
        self.results = []
        self.period_config = None
        self._active_task = None
        self._active_dialog = None

        self.setWindowTitle("Statistiques analytiques Géoplateforme 7.8.1")
        self.resize(1500, 980)
        root = QVBoxLayout(self)

        root.addLayout(self._build_header())

        self.hide_unused_endpoints = QCheckBox("Masquer les endpoints sans offre raccordée (usage = 0)")
        self.hide_unused_endpoints.setToolTip(
            "Un datastore peut avoir une dizaine d'endpoints (un par service technique : WMTS, "
            "WFS, CSW, téléchargement…) même quand peu d'offres y sont réellement raccordées. "
            "Cochez pour ne garder que les endpoints avec au moins une offre active."
        )
        self.hide_unused_endpoints.toggled.connect(self._refresh_producer_selector)

        self.tabs = QTabWidget()
        self.consumer_selector = DualSelector("Ma consommation, clés et permissions disponibles", "Éléments sélectionnés")
        self.producer_selector = ProducerTreeSelector("Objets producteur et groupes disponibles", "Objets producteur et groupes sélectionnés")
        self.producer_selector.layout().addWidget(self.hide_unused_endpoints)  # it only filters that list
        self.dashboard = DashboardWidget()
        self.datastore_info_tab = DatastoreInfoTab()
        self.datastore_info_tab.refreshListRequested.connect(self._refresh_datastore_list)
        self.datastore_info_tab.detailRequested.connect(self._load_datastore_detail)
        self.datastore_info_tab.exportRequested.connect(self._export_datastore_info)
        self.config_tab = ConfigTab()
        self.config_tab.runRequested.connect(lambda name: self._load_config(name, run=True))
        self.config_tab.editRequested.connect(lambda name: self._load_config(name, run=False))
        self.config_tab.exportRequested.connect(self._export_config)
        self.config_tab.importRequested.connect(self._import_config)
        self.config_tab.modelRequested.connect(self._export_model)
        self.config_tab.renameRequested.connect(self._rename_config)
        self.config_tab.duplicateRequested.connect(self._duplicate_config)
        self.config_tab.deleteRequested.connect(self._delete_config)
        self.tabs.addTab(self.config_tab, "Mes configurations")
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
        # everything between the header and the footer, with the help at its right
        body = QWidget()
        column = QVBoxLayout(body)
        column.setContentsMargins(0, 0, 0, 0)
        column.addWidget(self.tabs, 1)
        self.help_panel = HelpPanel()
        self.help_panel.closeRequested.connect(lambda: self.btn_help.setChecked(False))
        self.help_panel.glossaryRequested.connect(self._open_glossary)
        middle = QSplitter(Qt.Orientation.Horizontal)
        middle.setChildrenCollapsible(False)
        middle.addWidget(body)
        middle.addWidget(self.help_panel)
        middle.setStretchFactor(0, 1)
        middle.setSizes([1200, 310])
        root.addWidget(middle, 1)

        # The period only drives a query launched from Consommateur/Producteur ;
        # Dashboard only shows results already fetched, and Datastores has
        # nothing to do with a time period at all, so the panel (and its
        # "Interroger la sélection" button) would be pure clutter there.
        self.config_bar = ConfigBar()
        self.config_bar.saveRequested.connect(self._save_config)
        self.config_bar.updateRequested.connect(self._update_config)
        column.addWidget(self.config_bar)
        self.period_panel = PeriodPanel()
        self.period_panel.runRequested.connect(lambda: self._run_query())
        self.btn_run = self.period_panel.run_button
        column.addWidget(self.period_panel)

        # Same reasoning for the query-results exports: they export
        # self.results (a stats query), which the Datastores tab has nothing
        # to do with - it gets its own dedicated export instead.
        exports = QHBoxLayout()
        exports.addStretch()
        self.btn_export_csv = QPushButton("Exporter CSV…")
        self.btn_export_xlsx = QPushButton("Exporter XLSX analytique…")
        self.btn_export_csv.clicked.connect(self._export_csv)
        self.btn_export_xlsx.clicked.connect(self._export_xlsx)
        exports.addWidget(self.btn_export_csv)
        exports.addWidget(self.btn_export_xlsx)
        self.exports_widget = QWidget()
        self.exports_widget.setLayout(exports)
        column.addWidget(self.exports_widget)
        for signal in (self.consumer_selector.selectionChanged, self.producer_selector.selectionChanged,
                       self.period_panel.changed, self.hide_unused_endpoints.toggled):
            signal.connect(lambda *_: self._update_config_bar())
        self._refresh_configs()
        # who has saved configurations comes to launch one
        self.tabs.setCurrentWidget(self.config_tab if self.config_tab.rows else self.consumer_selector)
        self._update_context_panels_visibility(self.tabs.currentIndex())

        self.status_label = QLabel(
            "Chargez les données avec « Actualiser », sélectionnez des objets puis interrogez la période voulue."
        )
        self.status_label.setWordWrap(True)
        self.btn_close = QPushButton("Fermer")
        self.btn_close.clicked.connect(self.reject)
        footer = QHBoxLayout()
        footer.addWidget(self.status_label, 1)
        footer.addWidget(self.btn_close)
        root.addLayout(footer)
        self._glossary_dialog = None
        self.btn_help.setChecked(QgsSettings().value(HELP_OPEN, True, type=bool))  # open until folded once
        self._toggle_help(self.btn_help.isChecked())
        self.btn_help.toggled.connect(self._toggle_help)

        cached = cache_service.load_catalog(self.cache_store)
        if cached is not None:
            stale_note = " (peut-être obsolètes)" if cache_service.is_stale(cached.loaded_at, CACHE_MAX_AGE_SECONDS) else ""
            self.data_label.setText(f"Dernier chargement : {_when(cached.loaded_at)}{stale_note}")
            self.status_label.setText(
                "« Actualiser » relit la plateforme. Sa flèche permet de reprendre le dernier chargement sans "
                "réseau : il ne l'est jamais tout seul, pour ne pas masquer un jeton expiré."
            )

    def _build_header(self) -> QHBoxLayout:
        """The data the window works on at the left, the rest at the right."""
        header = QHBoxLayout()
        self.btn_refresh = QToolButton()
        self.btn_refresh.setText("Actualiser")
        self.btn_refresh.setIcon(QgsApplication.getThemeIcon("/mActionRefresh.svg"))
        self.btn_refresh.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.btn_refresh.setToolTip("Relit sur la plateforme ce que votre compte peut interroger.")
        self.btn_refresh.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
        self.btn_refresh.clicked.connect(self._load_from_api)
        menu = QMenu(self.btn_refresh)
        self.act_use_cache = menu.addAction("Reprendre le dernier chargement (sans réseau)")
        self.act_use_cache.triggered.connect(lambda _checked=False: self._load_from_cache())
        self.act_clear_cache = menu.addAction("Vider le cache")
        self.act_clear_cache.triggered.connect(lambda _checked=False: self._clear_cache())
        self.btn_refresh.setMenu(menu)
        header.addWidget(self.btn_refresh)
        self.data_label = QLabel("Aucune donnée chargée")
        header.addWidget(self.data_label)
        header.addStretch()

        self.btn_groups = QPushButton("Composer les groupes…")
        self.btn_groups.setEnabled(False)
        self.btn_settings = QPushButton("Connexion…")
        self.btn_settings.setToolTip("Choisir la configuration OAuth2 utilisée.")
        self.btn_help = QPushButton("Aide")
        self.btn_help.setCheckable(True)
        self.btn_help.setToolTip("Déplie ou replie, à droite, l'aide de l'onglet.")
        for button, icon, slot in (
            (self.btn_groups, "/mActionGroupItems.svg", self._open_group_editor),
            (self.btn_settings, "/mActionOptions.svg", self._open_settings),
            (self.btn_help, "/mActionHelpContents.svg", lambda: None),  # see _toggle_help
        ):
            button.setIcon(QgsApplication.getThemeIcon(icon))
            button.setAutoDefault(False)
            button.clicked.connect(lambda _checked=False, run=slot: run())
            header.addWidget(button)
        return header

    # -- side help ----------------------------------------------------------
    def _toggle_help(self, shown: bool) -> None:
        QgsSettings().setValue(HELP_OPEN, shown)
        self.help_panel.setVisible(shown)
        self._update_help()

    def _update_help(self) -> None:
        current = self.tabs.currentWidget()
        if current is self.dashboard_tabs:
            topic = "summary" if self.dashboard_tabs.currentWidget() is self.summary else "details"
        else:
            topic = {self.config_tab: "configs", self.consumer_selector: "consumer",
                     self.producer_selector: "producer", self.datastore_info_tab: "datastores"}[current]
        self.help_panel.show_topic(topic)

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
            QMessageBox.warning(self, "Authentification", "Configurez d'abord une configuration OAuth2 (bouton « Connexion… »).")
            return False
        return True

    def _busy_buttons(self) -> tuple:
        return (
            self.btn_refresh,
            self.act_use_cache,
            self.act_clear_cache,
            self.btn_run,
            self.btn_groups,
            self.config_bar,
            self.btn_export_csv,
            self.btn_export_xlsx,
            self.datastore_info_tab.btn_refresh_list,
            self.datastore_info_tab.btn_load_detail,
        )

    def _set_busy(self, busy: bool) -> None:
        for button in self._busy_buttons():
            button.setEnabled(not busy)
        self.config_tab.set_busy(busy)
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

    def _start_catalog_load(self, datastore_filter: set, then=None) -> None:
        task = CatalogLoadTask(datastore_filter=datastore_filter)
        dialog = ProgressDialog("Chargement du catalogue Géoplateforme", task, self)

        def on_loaded(catalog):
            self._finish_task()
            dialog.accept()
            cache_service.save_catalog(self.cache_store, catalog)
            self._apply_catalog(catalog)
            if then is not None:
                then()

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
            QMessageBox.information(self, "Cache", "Aucun cache local disponible : utilisez « Actualiser ».")
            return
        if cache_service.is_stale(catalog.loaded_at, CACHE_MAX_AGE_SECONDS):
            if QMessageBox.question(
                self, "Cache",
                f"Le cache local date du {_when(catalog.loaded_at)} et peut être obsolète. L'utiliser quand même ?",
            ) != QMessageBox.StandardButton.Yes:
                return
        self._apply_catalog(catalog)

    def _clear_cache(self) -> None:
        cache_service.clear(self.cache_store)
        QMessageBox.information(self, "Cache", "Le cache local a été vidé.")

    def _apply_catalog(self, catalog) -> None:
        self.catalog = catalog
        self.data_label.setText(f"{len(catalog.items)} objet(s) · chargés le {_when(catalog.loaded_at)}"
                                + (" (sans réseau)" if catalog.from_cache else ""))
        self.consumer_selector.set_available(catalog.by_scope("consumer"))
        self._refresh_producer_selector()
        self.btn_groups.setEnabled(bool(catalog.offerings()))
        self._update_config_bar()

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
        self._update_config_bar()

    def _update_context_panels_visibility(self, index: int) -> None:
        current = self.tabs.widget(index)
        selecting = current in (self.consumer_selector, self.producer_selector)
        self.config_bar.setVisible(selecting)
        self.period_panel.setVisible(selecting)
        # The Synthèse has its own export button.
        on_summary = current is self.dashboard_tabs and self.dashboard_tabs.currentWidget() is self.summary
        self.exports_widget.setVisible(current is self.dashboard_tabs and not on_summary)
        if hasattr(self, "help_panel"):
            self._update_help()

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
        period = next((key for key, value in automation.CALENDAR.items() if value == (view, offset)), None)
        if period:
            self.period_panel.set_preset(period)
        else:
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

        if view is None:  # a calendar period is compared with the one before it
            view, offset = automation.CALENDAR.get(self.period_panel.preset.currentData(), (None, offset))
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
            source = (f"Configuration « {self._loaded_name} » · "
                      if self._loaded_name and self._window_state() == self._loaded_state else "")
            self.status_label.setText(
                f"{source}Période {config.duration_days} jour(s) · {len(self.results)} réponse(s) obtenue(s) "
                f"sur {len(items)} objet(s) interrogé(s) · {missing} sans détail temporel exploitable."
            )

        def on_failed(message, status):
            self._finish_task()
            dialog.reject()
            self._show_operation_error("Interrogation", message, status)

        task.finishedWithResults.connect(on_finished)
        task.failed.connect(on_failed)
        self._start_task(task, dialog)

    # -- saved configurations ---------------------------------------------
    def _catalog_ids(self) -> set:
        return {item.item_id for item in self.catalog.items} if self.catalog else set()

    def _selected_entries(self) -> list:
        return self.consumer_selector.selected_items() + self.producer_selector.selected_items()

    def _window_state(self) -> tuple:
        """Everything a configuration records, to tell whether it was changed."""
        panel = self.period_panel
        period = panel.preset.currentData()
        days = tuple(d.date() for d in panel.dates()) if period == "custom" else ()
        return (sorted(e.item_id for e in self._selected_entries()), period, days, panel.details.isChecked(),
                panel.grain.currentData(), self.hide_unused_endpoints.isChecked())

    def _update_config_bar(self) -> None:
        state = self._window_state()
        self.config_bar.show_state(
            self._loaded_name, state != self._loaded_state, has_selection=bool(state[0]))

    def _attach(self, name: str) -> None:
        """The window now shows the configuration ``name`` (none if empty)."""
        self._loaded_name = name
        self._loaded_state = self._window_state() if name else None
        self._update_config_bar()

    def _refresh_configs(self) -> None:
        configs = self.configs.load()
        self.config_tab.refresh(configs)
        self.tabs.setTabText(self.tabs.indexOf(self.config_tab),
                             f"Mes configurations ({len(configs)})" if configs else "Mes configurations")

    def _ask_name(self, title: str, label: str, suggested: str) -> str:
        name, ok = QInputDialog.getText(self, title, label, text=suggested)
        return name.strip() if ok else ""

    def _may_replace(self, title: str, name: str) -> bool:
        existing = self.configs.get(name)
        return existing is None or QMessageBox.question(
            self, title, f"Remplacer la configuration « {existing.name} » ?") == QMessageBox.StandardButton.Yes

    def _store_window(self, name: str) -> None:
        """Saves the selection, the period and the options under ``name``."""
        start, end = self.period_panel.dates()
        try:
            config = saved_config.capture(
                name, self._selected_entries(), self.groups, self.catalog.offerings() if self.catalog else [],
                period=self.period_panel.preset.currentData(), start=start, end=end,
                details=self.period_panel.details.isChecked(), grain=self.period_panel.grain.currentData(),
                saved_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                hide_unused=self.hide_unused_endpoints.isChecked(),
            )
        except ValueError as exc:
            QMessageBox.warning(self, "Enregistrer la configuration", str(exc))
            return
        self.configs.save(config)
        self._refresh_configs()
        self._attach(config.name)
        self.status_label.setText(
            f"Configuration « {config.name} » enregistrée ({saved_config.period_text(config)}).")

    def _save_config(self) -> None:
        if not self._selected_entries():
            QMessageBox.information(
                self, "Enregistrer la configuration",
                "Sélectionnez d'abord des objets dans les onglets « Consommateur » ou « Producteur ».",
            )
            return
        period = self.period_panel.preset.currentData()
        if period == "custom":
            start, end = self.period_panel.dates()
            note = f"Dates fixes, du {start:%d/%m/%Y} au {end:%d/%m/%Y}."
        else:
            note = f"{dict(automation.PERIODS)[period]} : recalculée à chaque lancement."
        name = self._ask_name("Enregistrer la configuration", f"{note}\n\nNom de la configuration :",
                              self._loaded_name)
        if name and self._may_replace("Enregistrer la configuration", name):
            self._store_window(name)

    def _update_config(self) -> None:
        if self._loaded_name and self._may_replace("Mettre à jour", self._loaded_name):
            self._store_window(self._loaded_name)

    def _rename_config(self, name: str) -> None:
        new_name = self._ask_name("Renommer", "Nouveau nom :", name)
        if not new_name or new_name == name:
            return
        if new_name.casefold() != name.casefold() and not self._may_replace("Renommer", new_name):
            return
        self.configs.rename(name, new_name)
        if self._loaded_name.casefold() == name.casefold():
            self._loaded_name = new_name
        elif self._loaded_name.casefold() == new_name.casefold():
            self._loaded_name, self._loaded_state = "", None  # it has just been replaced
        self._refresh_configs()
        self._update_config_bar()
        self.status_label.setText(f"Configuration « {name} » renommée « {new_name} ».")

    def _duplicate_config(self, name: str) -> None:
        copy = self.configs.duplicate(name)
        self._refresh_configs()
        if copy:
            self.status_label.setText(f"Configuration « {copy} » créée.")

    def _delete_config(self, name: str) -> None:
        if QMessageBox.question(
            self, "Supprimer", f"Supprimer la configuration « {name} » ?"
        ) != QMessageBox.StandardButton.Yes:
            return
        self.configs.delete(name)
        if self._loaded_name.casefold() == name.casefold():
            self._loaded_name, self._loaded_state = "", None
        self._refresh_configs()
        self._update_config_bar()
        self.status_label.setText(f"Configuration « {name} » supprimée.")

    def _export_config(self, name: str) -> None:
        config = self.configs.get(name)
        if config is None:
            return
        try:
            data, personal = saved_config.export_data(config, self.groups)
        except ValueError as exc:
            QMessageBox.warning(self, "Exporter la configuration", str(exc))
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Exporter la configuration", str(Path(_documents()) / f"{_file_name(config.name)}.json"),
            "Configuration (*.json)")
        if not path:
            return
        if not path.lower().endswith(".json"):
            path += ".json"
        try:
            Path(path).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError as exc:
            QMessageBox.critical(self, "Exporter la configuration", str(exc))
            return
        note = f"\n\n{personal} clé(s) ou accès, propres à votre compte, n'y figurent pas." if personal else ""
        QMessageBox.information(
            self, "Exporter la configuration",
            f"Fichier écrit :\n{path}\n\nLe destinataire l'ajoute avec « Importer un fichier… ». Il ne contient aucun identifiant "
            f"de connexion.{note}")

    def _import_config(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Importer une configuration", _documents(), "Configuration (*.json)")
        if not path:
            return
        try:
            if Path(path).stat().st_size > 5_000_000:
                raise ValueError("Ce fichier est trop volumineux pour être une configuration.")
            try:
                data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                data = None
            config, shared = saved_config.import_data(data)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Importer une configuration", str(exc))
            return
        existing = self.configs.get(config.name)
        if existing is not None and QMessageBox.question(
            self, "Importer une configuration", f"Remplacer la configuration « {existing.name} » ?"
        ) != QMessageBox.StandardButton.Yes:
            return
        groups, added = saved_config.merge_groups(config, shared, self.groups, self.group_service)
        if added:
            self.groups = groups
            self.group_service.save(self.groups)
            chosen = {e.item_id for e in self.producer_selector.selected_items()}
            self._refresh_producer_selector()  # empties the selection
            self.producer_selector.select(chosen)
        self.configs.save(config)
        self._refresh_configs()
        self.status_label.setText(f"Configuration « {config.name} » importée.")
        note = "\nGroupe(s) ajouté(s) : " + ", ".join(added) if added else ""
        QMessageBox.information(
            self, "Importer une configuration", f"Configuration « {config.name} » importée.{note}")

    def _load_config(self, name: str, run: bool) -> None:
        """Puts the objects, the period and the options back in the window,
        then launches the query or lets the user adjust them first."""
        config = self.configs.get(name)
        if config is None or self._active_task is not None:
            return
        if saved_config.is_loaded(config, self.groups, self._catalog_ids()):
            self._apply_config(config, run)
            return
        if not self._connected():
            return
        loaded = {i.datastore_id for i in (self.catalog.items if self.catalog else []) if i.scope == "producer"}
        self._start_catalog_load(set(config.datastores) | (loaded - {""}), then=lambda: self._apply_config(config, run))

    def _apply_config(self, config, run: bool) -> None:
        ids = {entry["id"] for entry in config.objects}
        self.hide_unused_endpoints.setChecked(config.hide_unused)  # empties the selection: first
        hidden = {i.item_id for i in (self.catalog.items if self.catalog else [])
                  if i.kind == ENDPOINT and not i.endpoint_use}
        if ids & hidden:
            self.hide_unused_endpoints.setChecked(False)
        self.consumer_selector.select(ids)
        self.producer_selector.select(ids)
        chosen = self.producer_selector.selected_items()
        found = {e.item_id for e in chosen + self.consumer_selector.selected_items()}
        missing = [entry["label"] for entry in config.objects if entry["id"] not in found]
        if not found:
            QMessageBox.warning(
                self, "Charger", f"Aucun objet de « {config.name} » n'existe plus ou n'est accessible avec ce compte.")
            return
        if missing:
            QMessageBox.warning(
                self, "Charger", "Ces objets n'existent plus ou ne sont pas accessibles avec ce compte :\n"
                + "\n".join(f"- {label}" for label in missing[:15]))

        self.period_panel.set_options(config.details, config.grain)
        if config.period == "custom":
            self.period_panel.set_range(*automation.period_range(
                "custom", datetime.now(timezone.utc), *config.dates()))
        else:
            self.period_panel.set_preset(config.period)
        self._attach(config.name)
        self.tabs.setCurrentWidget(self.producer_selector if chosen else self.consumer_selector)
        self.status_label.setText(
            f"Configuration « {config.name} » chargée ({saved_config.period_text(config)}). Modifiez ce que vous "
            "voulez, puis « Interroger la sélection ».")
        if run:
            self._run_query()

    def _export_model(self, name: str) -> None:
        config = self.configs.get(name)
        if config is None:
            return
        try:
            model = model_builder.from_config(config, self.groups, self._catalog_ids())
        except ValueError as exc:
            QMessageBox.warning(self, "Exporter en modèle", str(exc))
            return
        folders = model_folders()
        Path(folders[0]).mkdir(parents=True, exist_ok=True)
        path, _ = QFileDialog.getSaveFileName(
            self, "Exporter en modèle", str(Path(folders[0]) / f"{_file_name(config.name)}.model3"),
            "Modèle de traitement (*.model3)")
        if not path:
            return
        if not path.lower().endswith(".model3"):
            path += ".model3"
        if not model.toFile(path):
            QMessageBox.critical(self, "Exporter en modèle", f"Impossible d'écrire :\n{path}")
            return
        in_toolbox = Path(path).resolve().parent in [Path(folder).resolve() for folder in folders]
        provider = QgsApplication.processingRegistry().providerById("model")
        if in_toolbox and provider is not None:
            provider.refreshAlgorithms()
            where = f"Il est dans la boîte à outils de traitements, sous « Modèles › {model_builder.GROUP} »."
        else:
            where = ("Pour l'ajouter à la boîte à outils de traitements : menu « Modèles », puis "
                     "« Ajouter un modèle à la boîte à outils… ».")
        QMessageBox.information(self, "Exporter en modèle", f"Modèle écrit :\n{path}\n\n{where}")

    # -- exports --------------------------------------------------------
    def _export_in_background(self, title: str, algorithm_id: str, parameters: dict, done) -> None:
        """Runs an export algorithm as a task; ``done(files)`` once written."""
        if self._active_task is not None:
            QMessageBox.information(
                self, "Opération en cours",
                "Une opération est déjà en cours ; patientez ou annulez-la avant d'en lancer une autre.",
            )
            return
        task = ExportTask(algorithm_id, parameters)

        def on_written(files):
            self._finish_task()
            self.status_label.setText("Export terminé.")
            done(files)

        def on_failed(message, _status):
            self._finish_task()
            self.status_label.setText("Export interrompu.")
            QMessageBox.critical(self, title, message)

        task.written.connect(on_written)
        task.failed.connect(on_failed)
        self.status_label.setText("Export en cours… QGIS reste utilisable.")
        self._active_task = task
        self._set_busy(True)
        QgsApplication.taskManager().addTask(task)

    def _export_results(self, title: str, done, **destination) -> None:
        """Exports the last query."""
        grains = [key for key, _ in automation.GRAINS]
        self._export_in_background(title, "exporter", {
            "RESULTATS": common.Table(tables.RESULT_COLUMNS, tables.result_rows(self.results, self.period_config)),
            "POINTS": common.Table(tables.POINT_COLUMNS, tables.point_rows(self.results)),
            "ERREURS": common.Table(tables.ERROR_COLUMNS,
                                    tables.error_rows(self.catalog.errors if self.catalog else [])),
            "PAS": grains.index(self.period_config.analysis_grain),
            **destination,
        }, done)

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
        self._export_results(
            "Export CSV",
            lambda written: QMessageBox.information(
                self, "Export CSV", "Fichiers écrits :\n" + "\n".join(Path(p).name for p in written)),
            DOSSIER_CSV=directory, PREFIXE=base_name.strip())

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
        self._export_results(
            "Export XLSX",
            lambda _written: QMessageBox.information(self, "Export XLSX", f"Classeur créé :\n{path}"),
            XLSX=path)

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
        self._export_in_background("Export Datastores", "exporter_entrepots", {
            "LISTE": common.Table(tables.DATASTORE_COLUMNS, tables.datastore_rows(refs, infos)),
            "STOCKAGE": common.Table(tables.STORAGE_COLUMNS, tables.storage_rows(infos)),
            "SERVICES": common.Table(tables.SERVICE_COLUMNS, tables.service_rows(infos)),
            "DOSSIER_CSV": directory, "PREFIXE": base_name.strip(),
        }, lambda written: QMessageBox.information(
            self, "Export Datastores", "Fichiers écrits :\n" + "\n".join(Path(p).name for p in written)))

    def _open_settings(self) -> None:
        SettingsDialog(self).exec()

    def _open_glossary(self) -> None:
        if self._glossary_dialog is None:
            self._glossary_dialog = GlossaryDialog(self)
        self._glossary_dialog.show()
        self._glossary_dialog.raise_()
        self._glossary_dialog.activateWindow()
