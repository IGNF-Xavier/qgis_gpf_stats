"""Films the videos of the documentation and takes its screenshots, in one pass, off
screen, with entirely fictitious data: real plugin widgets, fake API.

Run it with QGIS's Python (PyAV and Qt come with it)::

    python-qgis-ltr.bat tools/demo_video.py [--subtitles-in-picture]

Writes ``site_docs/videos/*.mp4`` and their ``.vtt``, and ``site_docs/images/*.png``.
With the option, writes ``dist/*_apercu.mp4`` with the subtitles drawn in the
picture, for review, and leaves the documentation alone.
"""
import math
import os
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BURN = "--subtitles-in-picture" in sys.argv
WORK = Path(tempfile.mkdtemp(prefix="demo_video_"))

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
os.environ["QGIS_CUSTOM_CONFIG_PATH"] = str(WORK / "profile")
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

import av  # noqa: E402
from qgis.core import QgsApplication  # noqa: E402
from qgis.PyQt.QtCore import QLibraryInfo, QPoint, QPointF, QRectF, Qt, QTranslator  # noqa: E402
from qgis.PyQt.QtGui import QColor, QFont, QImage, QPainter, QPen, QPolygonF  # noqa: E402
from qgis.PyQt.QtWidgets import (  # noqa: E402
    QDialog, QDialogButtonBox, QInputDialog, QLineEdit, QMainWindow, QMessageBox, QPushButton,
)
from qgis.PyQt.QtTest import QTest  # noqa: E402

app = QgsApplication([], True)
app.initQgis()
font = QFont("Segoe UI", 9)
font.setFamilies(["Segoe UI", "Segoe UI Emoji", "Segoe UI Symbol"])
app.setFont(font)
translator = QTranslator()
location = getattr(QLibraryInfo, "path", None) or QLibraryInfo.location
if translator.load("qtbase_fr", location(getattr(QLibraryInfo, "LibraryPath", QLibraryInfo).TranslationsPath)):
    app.installTranslator(translator)

from conftest import FakeTransport  # noqa: E402
from geoplateforme_usage_stats.automation import common  # noqa: E402
from geoplateforme_usage_stats.automation.provider import register  # noqa: E402
from geoplateforme_usage_stats.net.api_client import ApiClient  # noqa: E402
from geoplateforme_usage_stats.ui import main_dialog as md  # noqa: E402
from geoplateforme_usage_stats.ui.datastore_selection_dialog import DatastoreSelectionDialog  # noqa: E402

# -- fictitious platform ----------------------------------------------------
DS, NAME = "demo-ds", "Entrepôt Démo"
OFFERINGS = [("adr-wms", "Adresses démo", "WMS-VECTOR", "ep-wms", 5200), ("adr-wfs", "Adresses démo", "WFS", "ep-wfs", 2300),
             ("adr-plus", "Adresses enrichies", "WFS", "ep-wfs", 1500), ("parc", "Parcelles démo", "WFS", "ep-wfs", 700),
             ("adr-dl", "Adresses démo", "DOWNLOAD", "ep-dl", 110), ("parc-dl", "Parcelles démo", "DOWNLOAD", "ep-dl", 40)]
ENDPOINTS = [("ep-wms", "Diffusion WMS vecteur", "WMS-VECTOR", 5250), ("ep-wfs", "Diffusion WFS", "WFS", 4550),
             ("ep-dl", "Téléchargement", "DOWNLOAD", 152)]
WEEK = [1.0, 1.1, 1.05, 1.0, 0.9, 0.35, 0.3]


def stats(base):
    def answer(params):
        begin = datetime.fromisoformat(params["start"].replace("Z", "+00:00"))
        finish = datetime.fromisoformat(params["end"].replace("Z", "+00:00"))
        day, rows = begin.replace(hour=0, minute=0, second=0, microsecond=0), []
        while day <= finish:
            trend = 1 + 0.12 * math.sin(day.toordinal() / 9)
            value = int(base * WEEK[day.weekday()] * trend)
            rows.append({"begin_date": f"{day:%Y-%m-%d}T00:00:00.000Z", "end_date": f"{day:%Y-%m-%d}T23:00:00.000Z",
                         "hits": value, "data_transfer": value * 21000})
            day += timedelta(days=1)
        return {"total": {"hits": sum(r["hits"] for r in rows), "data_transfer": sum(r["data_transfer"] for r in rows)},
                "details": rows if params["details"] == "true" else []}
    return answer


transport = FakeTransport()
communities = [("demo-ds", NAME, "com-demo"), ("bac", "Bac à sable", "com-bac"), ("form", "Formation", "com-form")]
transport.when("/users/me", lambda p: {"communities_member": [
    {"community": {"_id": c, "datastore": d, "name": n}} for d, n, c in communities]})
transport.when("/users/me/permissions", lambda p: [{"_id": "perm", "offerings": [{"layer_name": "Fond de plan démo", "type": "WMTS-TMS"}]}])
transport.when("/users/me/keys", lambda p: [{"_id": "key", "name": "cle-demo", "type": "HASH"}])
transport.when("/users/me/keys/key/accesses", lambda p: [{"_id": "acc", "offering": {"_id": "adr-wfs", "layer_name": "Adresses démo", "type": "WFS"}}])
transport.when(f"/datastores/{DS}/offerings", lambda p: [{"_id": o[0]} for o in OFFERINGS])
transport.when(f"/datastores/{DS}/permissions", lambda p: [])
transport.when(f"/datastores/{DS}/endpoints", lambda p: [
    {"use": 2, "quota": 10, "endpoint": {"_id": e, "name": n, "type": t}} for e, n, t, _ in ENDPOINTS])
for key, name, kind, endpoint, base in OFFERINGS:
    detail = {"configuration": {"name": name}, "type": kind, "endpoint": {"_id": endpoint, "name": endpoint}}
    transport.when(f"/datastores/{DS}/offerings/{key}", lambda p, detail=detail: detail)
    transport.when(f"/datastores/{DS}/offerings/{key}/stats", stats(base))
for key, _, _, base in ENDPOINTS:
    transport.when(f"/datastores/{DS}/endpoints/{key}/stats", stats(base))
transport.when("/communities/com-demo/stats", stats(sum(e[3] for e in ENDPOINTS)))
transport.when("/users/me/stats", stats(640))
client = ApiClient(transport)

# -- camera -----------------------------------------------------------------
FPS, WIDTH, BAR, BODY, BAND = 15, 1360, 36, 940, 84  # wide enough for the side help
HEIGHT = BAR + BODY + BAND
READING_SPEED = 16  # characters per second


class Camera:
    def __init__(self, path: Path):
        self.container = av.open(str(path), "w")
        self.stream = self.container.add_stream("libx264", rate=FPS)
        self.stream.width, self.stream.height, self.stream.pix_fmt = WIDTH, HEIGHT, "yuv420p"
        self.stream.options = {"crf": "27", "preset": "slow", "tune": "stillimage"}
        self.frames = 0
        self.cursor = QPointF(WIDTH / 2, 520)
        self.menu = None  # (menu, x, y)
        self.cues = []  # (first frame, text)
        self.windows = []  # extra windows drawn over the main one
        self.main = None
        self.card = None

    # picture
    def _window(self, painter, widget, x, y):
        width = widget.width()
        painter.fillRect(x - 1, y - 1, width + 2, widget.height() + BAR + 2, QColor("#8a8a8a"))
        painter.fillRect(x, y, width, BAR, QColor("#f3f3f3"))
        painter.setPen(QColor("#202020"))
        painter.setFont(QFont("Segoe UI", 10))
        painter.drawText(QRectF(x + 12, y, width - 24, BAR), Qt.AlignmentFlag.AlignVCenter, widget.windowTitle())
        painter.drawPixmap(x, y + BAR, widget.grab())

    def origin(self, widget):
        """Where a secondary window is drawn: centred over the main one."""
        if widget is self.main:
            return 0, 0
        return (WIDTH - widget.width()) // 2, (BAR + BODY - widget.height() - BAR) // 2

    def scene(self) -> QImage:
        for _ in range(4):  # Qt shows and hides scroll bars on later passes of the event loop
            app.processEvents()
            time.sleep(0.01)
        image = QImage(WIDTH, HEIGHT, QImage.Format.Format_RGB888)
        image.fill(QColor("#1d2433"))
        painter = QPainter(image)
        if self.card:
            title, lines = self.card
            painter.setPen(QColor("#ffffff"))
            painter.setFont(QFont("Segoe UI", 28, QFont.Weight.Bold))
            painter.drawText(QRectF(0, 330, WIDTH, 80), Qt.AlignmentFlag.AlignCenter, title)
            painter.setFont(QFont("Segoe UI", 16))
            painter.drawText(QRectF(0, 430, WIDTH, 120), Qt.AlignmentFlag.AlignCenter, "\n".join(lines))
        else:
            self._window(painter, self.main, 0, 0)
            for widget in self.windows:
                painter.fillRect(0, BAR, WIDTH, BODY, QColor(0, 0, 0, 60))
                self._window(painter, widget, *self.origin(widget))
            if self.menu:
                menu, x, y = self.menu
                painter.fillRect(x - 1, y - 1, menu.width() + 2, menu.height() + 2, QColor("#8a8a8a"))
                painter.drawPixmap(x, y, menu.grab())
        painter.end()
        return image

    def _emit(self, scene: QImage, cursor=True, ring=0.0):
        image = QImage(scene)
        painter = QPainter(image)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if ring:
            painter.setPen(QPen(QColor(230, 80, 20, int(255 * (1 - ring))), 4))
            painter.drawEllipse(self.cursor, 8 + 26 * ring, 8 + 26 * ring)
        if cursor and not self.card:
            x, y = self.cursor.x(), self.cursor.y()
            arrow = [(0, 0), (0, 22), (5, 17), (9, 26), (13, 24), (9, 16), (16, 16)]
            painter.setPen(QPen(QColor("#000000"), 1.5))
            painter.setBrush(QColor("#ffffff"))
            painter.drawPolygon(QPolygonF([QPointF(x + a, y + b) for a, b in arrow]))
        if BURN and self.cues:
            painter.setPen(QColor("#ffffff"))
            painter.setFont(QFont("Segoe UI", 16))
            painter.drawText(QRectF(40, BAR + BODY + 4, WIDTH - 80, BAND - 8),
                             Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, self.cues[-1][1])
        painter.end()
        bits = image.constBits()
        bits.setsize(image.sizeInBytes())
        frame = av.VideoFrame(WIDTH, HEIGHT, "rgb24")
        line, source, data = frame.planes[0].line_size, image.bytesPerLine(), bytes(bits)
        frame.planes[0].update(b"".join(data[i * source:i * source + WIDTH * 3].ljust(line, b"\0") for i in range(HEIGHT)))
        frame.pts, frame.time_base = self.frames, Fraction(1, FPS)
        for packet in self.stream.encode(frame):
            self.container.mux(packet)
        self.frames += 1

    # actions
    def say(self, text):
        if self.cues and self.cues[-1][1]:  # leave time to read the previous subtitle
            start, previous = self.cues[-1]
            missing = len(previous) / READING_SPEED - (self.frames - start) / FPS
            if missing > 0:
                self.hold(missing)
        self.cues.append((self.frames, text))

    def hold(self, seconds):
        scene = self.scene()
        for _ in range(round(seconds * FPS)):
            self._emit(scene)

    def point(self, widget, position: QPoint = None, window=None, seconds=0.8):
        window = window or self.main
        local = widget.mapTo(window, position if position is not None else widget.rect().center())
        x, y = self.origin(window)
        self.move(QPointF(x + local.x(), y + BAR + local.y()), seconds)

    def move(self, target: QPointF, seconds=0.8):
        start, scene = QPointF(self.cursor), self.scene()
        steps = max(1, round(seconds * FPS))
        for i in range(1, steps + 1):
            t = i / steps
            eased = t * t * (3 - 2 * t)
            self.cursor = start + (target - start) * eased
            self._emit(scene)

    def ripple(self):
        scene = self.scene()
        for i in range(1, 6):
            self._emit(scene, ring=i / 6)

    def click(self, widget, position=None, window=None, action=None, after=0.6):
        self.point(widget, position, window)
        self.ripple()
        (action or widget.click)()
        app.processEvents()
        self.hold(after)

    def choose(self, button, key, actions, after=0.6):
        """Opens the « ⋯ » menu of a card and clicks one of its entries."""
        self.click(button, action=lambda: None, after=0.0)
        menu, action = button.menu(), actions[key]
        menu.popup(button.mapToGlobal(QPoint(0, button.height())))
        app.processEvents()
        corner = button.mapTo(self.main, QPoint(button.width(), button.height()))
        x, y = corner.x() - menu.width(), corner.y() + BAR
        self.menu = (menu, x, y)
        self.hold(1.2)
        spot = menu.actionGeometry(action).center()
        self.move(QPointF(x + spot.x(), y + spot.y()))
        menu.setActiveAction(action)
        self.hold(0.6)
        self.ripple()
        self.menu = None
        menu.hide()
        action.trigger()
        app.processEvents()
        self.hold(after)

    def close(self):
        for packet in self.stream.encode():
            self.container.mux(packet)
        self.container.close()

    def vtt(self, path: Path):
        def stamp(frame):
            seconds = frame / FPS
            return f"{int(seconds // 3600):02d}:{int(seconds // 60) % 60:02d}:{seconds % 60:06.3f}"

        ends = [frame for frame, _ in self.cues[1:]] + [self.frames]
        line = f"{100 * (BAR + BODY) / HEIGHT + 0.5:.1f}%"  # inside the empty band under the window
        blocks = [f"{stamp(start)} --> {stamp(end)} line:{line}\n{text}" for (start, text), end in zip(self.cues, ends) if text]
        path.write_text("WEBVTT\n\n" + "\n\n".join(blocks) + "\n", encoding="utf-8")


# -- the films ---------------------------------------------------------------
videos, images = ROOT / "site_docs" / "videos", ROOT / "site_docs" / "images"
videos.mkdir(parents=True, exist_ok=True)
(ROOT / "dist").mkdir(exist_ok=True)
SITE = "ignf-xavier.github.io/qgis_gpf_stats"
camera = None  # the one filming
pending = []  # messages shown by the plugin, filmed once it is idle again


class Iface:
    def __init__(self):
        self.window = QMainWindow()

    def mainWindow(self):
        return self.window


iface = Iface()
os.chdir(WORK)  # exported files land here, and only their names are shown
register()
common.make_client = lambda: client
md.MainDialog._connected = lambda self: True


def save_name(parent, caption, *args, **kwargs):
    if "modèle" in caption:
        return "Rapport mensuel adresses.model3", ""
    if "configuration" in caption:
        return "Rapport mensuel adresses.json", ""
    return "stats_demo.xlsx", ""


md.QFileDialog.getSaveFileName = staticmethod(save_name)
md.QFileDialog.getOpenFileName = staticmethod(lambda *a, **k: ("Rapport mensuel adresses.json", ""))
md.QMessageBox.information = staticmethod(lambda parent, title, text, *a, **k: pending.append((title, text)))


def pump(dialog):
    deadline = time.time() + 120
    app.processEvents()
    while dialog._active_task is not None:
        app.processEvents()
        time.sleep(0.01)
        assert time.time() < deadline, "tâche bloquée"
    app.processEvents()


def overlay(widget, text, seconds):
    widget.show()
    app.processEvents()
    camera.windows = [widget]
    camera.say(text)
    camera.hold(seconds)


def message(text, seconds=3.0):
    """Plays the message the plugin has just shown, under the subtitle ``text``."""
    title, content = pending.pop(0)
    box = QMessageBox(QMessageBox.Icon.Information, title, content, QMessageBox.StandardButton.Ok)
    overlay(box, text, seconds)
    camera.click(box.button(QMessageBox.StandardButton.Ok), window=box, action=lambda: None, after=0.2)
    camera.windows = []
    box.hide()


def ask(parent, title, text, *args, **kwargs):
    box = QMessageBox(QMessageBox.Icon.Question, title, text,
                      QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
    overlay(box, "Une confirmation évite d'écraser un réglage par mégarde.", 2.0)
    camera.click(box.button(QMessageBox.StandardButton.Yes), window=box, action=lambda: None, after=0.2)
    camera.windows = []
    box.hide()
    return QMessageBox.StandardButton.Yes


md.QMessageBox.question = staticmethod(ask)


def type_name(parent, title, label, *args, **kwargs):
    box = QInputDialog(parent)
    box.setWindowTitle(title)
    box.setLabelText(label)
    box.resize(520, box.sizeHint().height())
    overlay(box, "Donnez-lui un nom. La période « Dernier mois complet » sera recalculée à chaque lancement.", 1.5)
    field = box.findChild(QLineEdit)
    camera.point(field, window=box)
    name = "Rapport mensuel adresses"
    for count in range(1, len(name) + 1):
        box.setTextValue(name[:count])
        camera.hold(1 / FPS)
    camera.hold(0.8)
    buttons = box.findChild(QDialogButtonBox)
    camera.click(buttons.button(QDialogButtonBox.StandardButton.Ok), window=box, action=lambda: None, after=0.2)
    camera.windows = []
    box.hide()
    return name, True


md.QInputDialog.getText = staticmethod(type_name)


def pick_datastores(self):
    """Stands for the modal exec() of the datastore picker: the film plays inside it."""
    overlay(self, "Choisissez les entrepôts à charger : moins il y en a, plus c'est rapide.", 3.0)
    uncheck = next(b for b in self.findChildren(QPushButton) if b.text() == "Tout décocher")
    camera.click(uncheck, window=self)
    item = next(self.list.item(i) for i in range(self.list.count()) if self.list.item(i).text().startswith(NAME))
    spot = self.list.visualItemRect(item).topLeft() + QPoint(12, self.list.visualItemRect(item).height() // 2)
    camera.click(self.list.viewport(), spot, self, lambda: item.setCheckState(Qt.CheckState.Checked), 1.2)
    ok = self.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Ok)
    camera.click(ok, window=self, action=lambda: None, after=0.2)
    camera.windows = []
    self.hide()
    return QDialog.DialogCode.Accepted


DatastoreSelectionDialog.exec = pick_datastores


def open_window():
    dialog = md.MainDialog(iface, iface.window)
    dialog.resize(WIDTH, BODY)
    dialog.show()
    for _ in range(5):
        app.processEvents()
    assert dialog.width() == WIDTH, f"la fenêtre déborde de l'image : {dialog.width()}"
    camera.main = dialog
    return dialog


def shot(name):
    """A screenshot of the documentation, taken on the way."""
    if not BURN:
        app.processEvents()
        assert camera.main.grab().save(str(images / f"{name}.png")), name


def tab(widget, text=None, seconds=0.6):
    tabs = camera.main.tabs
    index, bar = tabs.indexOf(widget), tabs.tabBar()
    if text:
        camera.say(text)
    camera.click(bar, bar.tabRect(index).center(), action=lambda: tabs.setCurrentIndex(index), after=seconds)


def press(button, after=0.6):
    camera.click(button, action=button.click, after=0.0)
    pump(camera.main)
    camera.hold(after)


def title_card(title, lines, seconds=3.5):
    camera.card = (title, lines)
    camera.say("")
    camera.hold(seconds)
    camera.card = None


def film(name, scenario):
    global camera
    target = ROOT / "dist" / f"{name}_apercu.mp4" if BURN else videos / f"{name}.mp4"
    camera = Camera(target)
    scenario()
    camera.say("")
    camera.card = ("Documentation et tutoriels", [SITE])
    camera.hold(3.0)
    camera.close()
    if not BURN:
        camera.vtt(videos / f"{name}.vtt")
    assert not pending, f"message non filmé : {pending}"
    print(f"{target.name} : {camera.frames / FPS:.0f} s, {target.stat().st_size / 1e6:.1f} Mo, "
          f"{len([c for c in camera.cues if c[1]])} sous-titres")


# -- 1. the tour of the plugin -----------------------------------------------
def tour():
    title_card("Statistiques Géoplateforme pour QGIS",
               ["Ce que vous consommez, et ce que consomment vos données", "Démonstration avec des données fictives"])
    dlg = open_window()
    camera.say("Le plugin affiche les statistiques d'usage de la Géoplateforme dans QGIS.")
    camera.hold(3.5)
    camera.say("À droite, une aide suit l'onglet que vous consultez.")
    camera.point(dlg.help_panel.title)
    camera.hold(2.5)
    camera.say("Commencez par charger le catalogue depuis la plateforme.")
    camera.point(dlg.btn_refresh)
    camera.hold(1.5)
    camera.click(dlg.btn_refresh, action=dlg.btn_refresh.click, after=0.1)
    camera.hold(0.6)
    pump(dlg)
    camera.say("Les appels se font en arrière-plan : QGIS reste utilisable pendant le chargement.")
    camera.hold(3.5)

    producer = dlg.producer_selector
    tab(producer, "Côté producteur, les objets sont rangés par type puis par entrepôt.", 2.5)
    shot("aide")
    camera.say("L'aide se replie d'un clic. Le bouton « Aide » la fait revenir.")
    camera.click(dlg.help_panel.btn_close, after=2.5)
    tree = producer.tree
    category = next(tree.topLevelItem(i) for i in range(tree.topLevelItemCount())
                    if "Offerings" in tree.topLevelItem(i).text(0))
    node = category.child(0)
    camera.say("Sélectionnez l'entrepôt sous « Offerings » pour prendre toutes ses offres d'un coup.")
    camera.click(tree.viewport(), tree.visualItemRect(node).center(), action=lambda: QTest.mouseClick(
        tree.viewport(), Qt.MouseButton.LeftButton, pos=tree.visualItemRect(node).center()), after=1.0)
    add = next(b for b in producer.findChildren(QPushButton) if b.text() == ">>>")
    camera.click(add, after=2.5)
    tree.expandToDepth(1)
    shot("producteur")

    summary = dlg.summary
    tab(dlg.dashboard_tabs, "Ouvrez le Dashboard.", 1.5)
    camera.say("Un clic sur « Mois » interroge la plateforme pour le dernier mois complet.")
    camera.point(summary.view_buttons["month"])
    camera.hold(1.8)
    press(summary.view_buttons["month"], 1.0)
    camera.say("La synthèse compare la période à la précédente : requêtes, volume, moyenne par jour.")
    for tile in (summary.kpi_hits, summary.kpi_volume, summary.kpi_average):
        camera.point(tile.value)
        camera.hold(1.0)
    shot("synthese")
    camera.say("Le graphique répartit les requêtes par jour et par service…")
    camera.point(summary.chart)
    camera.hold(3.0)
    camera.say("… et à droite figure le classement des produits.")
    camera.point(summary.products)
    camera.hold(3.0)
    if summary.banner.isVisible():
        camera.say("Au-delà de 30 jours, un bandeau précise d'où vient le détail par produit.")
        camera.point(summary.banner)
        camera.hold(3.5)
    camera.say("Semaine, trimestre et année fonctionnent de la même façon.")
    press(summary.view_buttons["week"], 2.0)
    shot("synthese-semaine")  # README
    camera.say("Le contrôle de fiabilité vérifie les journées récentes, une par une.")
    camera.point(summary.strip)
    camera.hold(3.5)
    camera.say("Basculez le graphique en volume transféré…")
    camera.click(summary.metric_button, after=2.5)
    camera.click(summary.metric_button, after=0.5)
    camera.say("… ou affichez les valeurs dans un tableau.")
    camera.click(summary.table_button, after=3.0)
    shot("synthese-tableau")
    camera.click(summary.table_button, after=0.5)

    camera.say("L'onglet « Détails » reprend les résultats niveau par niveau.")
    bar = dlg.dashboard_tabs.tabBar()
    camera.click(bar, bar.tabRect(1).center(), action=lambda: dlg.dashboard_tabs.setCurrentIndex(1), after=3.5)
    shot("details")
    camera.click(bar, bar.tabRect(0).center(), action=lambda: dlg.dashboard_tabs.setCurrentIndex(0), after=0.3)

    consumer = dlg.consumer_selector
    tab(consumer, "Pour suivre votre propre consommation, allez dans « Consommateur ».", 2.0)
    shot("consommation")
    available = consumer.available.list
    total = available.item(0)
    camera.say("« Ma consommation » est en tête de liste, suivie de vos clés et de leurs accès.")
    camera.point(available.viewport(), available.visualItemRect(total).center())
    camera.hold(3.0)
    camera.say("Ajoutez-la à la sélection.")
    camera.click(available.viewport(), available.visualItemRect(total).center(),
                 action=lambda: consumer._move(available, consumer.selected.list, [total]), after=2.0)
    tab(dlg.dashboard_tabs, "De retour au Dashboard, demandez la semaine.", 1.0)
    press(summary.view_buttons["week"], 1.0)
    camera.say("La synthèse montre maintenant votre consommation.")
    camera.hold(3.5)
    shot("synthese-consommation")
    camera.say("Le choix en haut revient à vos données sans réinterroger la plateforme.")
    camera.click(summary.scope_buttons["producer"], after=3.0)

    camera.say("Exportez les résultats dans un classeur Excel.")
    camera.point(summary.export_button)
    camera.hold(1.2)
    press(summary.export_button, 0.2)
    message("Le classeur reprend les données de la période, avec ses graphiques.", 3.5)

    stores = dlg.datastore_info_tab
    tab(stores, "L'onglet « Datastores » montre le stockage et les quotas de vos entrepôts.", 2.0)
    press(stores.btn_refresh_list, 0.8)
    row = next(r for r in range(stores.table.rowCount()) if stores.table.item(r, 1).text() == NAME)
    box = stores.table.item(row, 0)
    spot = stores.table.visualItemRect(box).center()
    camera.say("Cochez un entrepôt, puis chargez son détail.")
    camera.click(stores.table.viewport(), spot, action=lambda: box.setCheckState(Qt.CheckState.Checked), after=0.6)
    press(stores.btn_load_detail, 0.6)
    name = stores.table.item(row, 1)
    camera.click(stores.table.viewport(), stores.table.visualItemRect(name).center(),
                 action=lambda: stores.table.selectRow(row), after=0.6)
    camera.say("Une ligne en couleur signale un quota bientôt atteint.")
    camera.point(stores.detail_tree)
    camera.hold(3.5)
    shot("entrepots")
    camera.say("Pour retrouver un réglage d'un clic, voyez la vidéo sur les configurations.")
    camera.hold(3.5)
    dlg.close()


# -- 2. saved configurations -------------------------------------------------
def configurations():
    title_card("Enregistrer, relancer, partager",
               ["Vos réglages gardés sous un nom", "Démonstration avec des données fictives"])
    dlg = open_window()
    dlg._start_catalog_load({DS})
    pump(dlg)
    catalog = dlg.catalog
    by_kind = lambda kind: [i for i in catalog.items if i.kind == kind]
    now = datetime.now(timezone.utc)
    for name, entries, period in (
        ("Suivi hebdomadaire", by_kind(md.ENDPOINT)[:2], "last_week"),
        ("Ma consommation", by_kind("user_total"), "last7"),
    ):
        first, last = md.automation.period_range(period, now)
        dlg.configs.save(md.saved_config.capture(
            name, entries, dlg.groups, catalog.offerings(), period=period, start=first, end=last,
            details=True, grain="day", saved_at=now.isoformat(timespec="seconds")))
    dlg._refresh_configs()

    producer = dlg.producer_selector
    tab(producer, "Choisissez les objets à suivre.", 0.8)
    wanted = {i.item_id for i in by_kind(md.ENDPOINT) + by_kind(md.COMMUNITY)}
    add = next(b for b in producer.findChildren(QPushButton) if b.text() == ">>>")
    camera.click(add, action=lambda: producer.select(wanted), after=1.5)
    panel = dlg.period_panel
    camera.say("Réglez la période et le regroupement.")
    camera.click(panel.preset, action=lambda: panel.set_preset("last_month"), after=1.0)
    camera.click(panel.grain, action=lambda: panel.grain.setCurrentIndex(panel.grain.findData("week")), after=1.0)
    camera.say("Puis enregistrez la configuration.")
    camera.point(dlg.config_bar.btn_save)
    camera.hold(1.0)
    camera.click(dlg.config_bar.btn_save, action=dlg.config_bar.btn_save.click, after=1.5)

    saved = "Rapport mensuel adresses"
    tab(dlg.config_tab, "Elle rejoint la liste « Mes configurations ».", 2.5)
    row = dlg.config_tab.rows[saved]
    camera.say("Dépliez une carte pour voir la période, les services et les données concernées.")
    camera.click(row.btn_unfold, after=4.0)
    shot("configurations")
    camera.say("« Lancer » recharge tous les paramètres et interroge la plateforme.")
    camera.point(row.btn_run)
    camera.hold(1.5)
    press(row.btn_run, 1.0)
    tab(dlg.dashboard_tabs, "Les résultats sont dans le Dashboard.", 3.0)

    tab(dlg.config_tab, "« Modifier » recharge tout sans interroger.", 1.0)
    row = dlg.config_tab.rows[saved]
    press(row.btn_edit, 1.5)
    camera.say("Changez ce que vous voulez : la configuration est signalée « modifiée ».")
    camera.click(panel.preset, action=lambda: panel.set_preset("last_quarter"), after=2.5)
    shot("configuration-modifiee")
    camera.say("Mettez-la à jour, ou enregistrez-en une autre à côté.")
    camera.click(dlg.config_bar.btn_update, action=dlg.config_bar.btn_update.click, after=2.0)

    tab(dlg.config_tab, "Pour la partager, exportez-la dans un fichier.", 1.0)
    row = dlg.config_tab.rows[saved]
    camera.choose(row.btn_more, "export", row.actions_by_key, after=0.2)
    message("Le fichier ne contient ni identifiant de connexion, ni clé.", 4.0)
    dlg.configs.delete(saved)  # as on the colleague's computer
    dlg._refresh_configs()
    camera.say("Chez la personne qui le reçoit : « Importer un fichier… ».")
    camera.hold(2.0)
    camera.click(dlg.config_tab.btn_import, action=dlg.config_tab.btn_import.click, after=0.2)
    message("La configuration est ajoutée à sa liste, prête à être lancée.", 3.0)
    camera.hold(1.5)

    row = dlg.config_tab.rows[saved]
    camera.say("Elle s'exporte aussi en modèle Processing (.model3), aux dates modifiables.")
    camera.hold(1.5)
    camera.choose(row.btn_more, "model", row.actions_by_key, after=0.2)
    message("Rangé dans le dossier des modèles, proposé par défaut, il apparaît dans la boîte à outils.", 4.0)
    dlg.close()


DETAIL = {
    "name": NAME, "technical_name": "demo", "active": True,
    "storages": {
        "data": [{"use": 4_200_000_000, "quota": 10_000_000_000, "storage": {"name": "Base PostgreSQL", "type": "POSTGRESQL"}},
                 {"use": 9_400_000_000, "quota": 10_000_000_000, "storage": {"name": "Objets", "type": "S3"}}],
        "uploads": {"use": 600_000_000, "quota": 10_000_000_000, "storage": {"name": "Dépôts", "type": "FILESYSTEM"}},
    },
    "endpoints": [{"use": use, "quota": 10, "endpoint": {"name": label, "technical_name": key, "type": kind, "open": True}}
                  for (key, label, kind, _), use in zip(ENDPOINTS, (1, 3, 2))],
}
transport.when(f"/datastores/{DS}", lambda p: DETAIL)

film("demo", tour)
film("configurations", configurations)
assert (WORK / "stats_demo.xlsx").exists(), "export absent"
assert (WORK / "Rapport mensuel adresses.model3").exists(), "modèle absent"
