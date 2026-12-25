"""Films the demonstration video of the documentation, off screen, with entirely
fictitious data: real plugin widgets, fake API.

Run it with QGIS's Python (PyAV and Qt come with it)::

    python-qgis-ltr.bat tools/demo_video.py [--subtitles-in-picture]

Writes ``site_docs/videos/demo.mp4`` and ``demo.vtt``. With the option, writes
``dist/demo_apercu.mp4`` with the subtitles drawn in the picture, for review.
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
from qgis.PyQt.QtWidgets import QDialog, QDialogButtonBox, QMainWindow, QMessageBox, QPushButton  # noqa: E402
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
FPS, WIDTH, BAR, BODY, BAND = 15, 1280, 36, 940, 84
HEIGHT = BAR + BODY + BAND
READING_SPEED = 16  # characters per second


class Camera:
    def __init__(self, path: Path):
        self.container = av.open(str(path), "w")
        self.stream = self.container.add_stream("libx264", rate=FPS)
        self.stream.width, self.stream.height, self.stream.pix_fmt = WIDTH, HEIGHT, "yuv420p"
        self.stream.options = {"crf": "27", "preset": "slow", "tune": "stillimage"}
        self.frames = 0
        self.cursor = QPointF(640, 520)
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
        target = QPointF(x + local.x(), y + BAR + local.y())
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


# -- the film ---------------------------------------------------------------
videos = ROOT / "site_docs" / "videos"
videos.mkdir(parents=True, exist_ok=True)
(ROOT / "dist").mkdir(exist_ok=True)
target = ROOT / "dist" / "demo_apercu.mp4" if BURN else videos / "demo.mp4"
camera = Camera(target)


class Iface:
    def __init__(self):
        self.window = QMainWindow()

    def mainWindow(self):
        return self.window


iface = Iface()
os.chdir(WORK)  # the exported workbook lands here, and only its name is shown
register()
common.make_client = lambda: client
md.MainDialog._connected = lambda self: True
md.QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: ("stats_demo.xlsx", ""))


def pump(dialog):
    deadline = time.time() + 60
    app.processEvents()
    while dialog._active_task is not None:
        app.processEvents()
        time.sleep(0.01)
        assert time.time() < deadline, "tâche bloquée"
    app.processEvents()


def pick_datastores(self):
    """Stands for the modal exec() of the datastore picker: the film plays inside it."""
    self.show()
    app.processEvents()
    camera.windows = [self]
    camera.say("Choisissez les entrepôts à charger : moins il y en a, plus c'est rapide.")
    camera.hold(3.0)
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


def show_message(parent, title, text, *args, **kwargs):
    box = QMessageBox(QMessageBox.Icon.Information, title, text, QMessageBox.StandardButton.Ok)
    box.show()
    app.processEvents()
    camera.windows = [box]
    camera.say("Le classeur Excel reprend les données de la période, avec ses graphiques.")
    camera.hold(3.5)
    camera.click(box.button(QMessageBox.StandardButton.Ok), window=box, action=lambda: None, after=0.2)
    camera.windows = []
    box.hide()


DatastoreSelectionDialog.exec = pick_datastores
md.QMessageBox.information = staticmethod(show_message)

dlg = md.MainDialog(iface, iface.window)
dlg.resize(WIDTH, BODY)
dlg.show()
app.processEvents()
camera.main = dlg


def tab(index, text=None, seconds=0.6):
    bar = dlg.tabs.tabBar()
    if text:
        camera.say(text)
    camera.click(bar, bar.tabRect(index).center(), action=lambda: dlg.tabs.setCurrentIndex(index), after=seconds)


def view(key, seconds=0.4):
    button = dlg.summary.view_buttons[key]
    camera.click(button, action=button.click, after=0.1)
    pump(dlg)
    camera.hold(seconds)


camera.card = ("Statistiques Géoplateforme pour QGIS", ["Ce que vous consommez, et ce que consomment vos données",
                                                     "Démonstration avec des données fictives"])
camera.say("")
camera.hold(3.5)
camera.card = None

camera.say("Le plugin affiche les statistiques d'usage de la Géoplateforme dans QGIS.")
camera.hold(3.5)
camera.say("Commencez par charger le catalogue depuis la plateforme.")
camera.point(dlg.btn_refresh)
camera.hold(2.2)
camera.click(dlg.btn_refresh, action=dlg.btn_refresh.click, after=0.1)
camera.hold(0.6)
pump(dlg)
camera.say("Vos objets sont chargés : entrepôts, offres, clés et permissions.")
camera.hold(3.5)

tab(1, "Côté producteur, les objets sont rangés par type puis par entrepôt.", 2.5)
tree = dlg.producer_selector.tree
category = next(tree.topLevelItem(i) for i in range(tree.topLevelItemCount()) if "Offerings" in tree.topLevelItem(i).text(0))
node = category.child(0)
camera.say("Sélectionnez l'entrepôt sous « Offerings » pour prendre toutes ses offres d'un coup.")
camera.click(tree.viewport(), tree.visualItemRect(node).center(),
             action=lambda: QTest.mouseClick(tree.viewport(), Qt.MouseButton.LeftButton, pos=tree.visualItemRect(node).center()), after=1.0)
add = next(b for b in dlg.producer_selector.findChildren(QPushButton) if b.text() == ">>>")
camera.click(add, after=2.5)

tab(2, "Ouvrez le Dashboard.", 1.5)
camera.say("Un clic sur « Mois » interroge la plateforme pour le dernier mois complet.")
camera.point(dlg.summary.view_buttons["month"])
camera.hold(2.2)
view("month", 1.0)
camera.say("La synthèse compare la période à la précédente : requêtes, volume, moyenne par jour.")
for tile in (dlg.summary.kpi_hits, dlg.summary.kpi_volume, dlg.summary.kpi_average):
    camera.point(tile.value)
    camera.hold(1.0)
camera.say("Le graphique répartit les requêtes par jour et par service…")
camera.point(dlg.summary.chart)
camera.hold(3.0)
camera.say("… et à droite figure le classement des produits.")
camera.point(dlg.summary.products)
camera.hold(3.0)
camera.say("Au-delà de 30 jours, un bandeau précise d'où vient le détail par produit.")
camera.point(dlg.summary.banner)
camera.hold(3.5)
camera.say("Semaine, trimestre et année fonctionnent de la même façon.")
view("week", 2.0)
camera.say("Le contrôle de fiabilité vérifie les journées récentes, une par une.")
camera.point(dlg.summary.strip)
camera.hold(4.0)
camera.say("Basculez le graphique en volume transféré…")
camera.click(dlg.summary.metric_button, after=2.8)
camera.say("… ou affichez les valeurs dans un tableau.")
camera.click(dlg.summary.table_button, after=3.2)
camera.click(dlg.summary.table_button, after=0.5)
camera.click(dlg.summary.metric_button, after=0.8)

tab(0, "Pour suivre votre propre consommation, allez dans « Consommateur ».", 2.0)
available = dlg.consumer_selector.available.list
total = available.item(0)
camera.say("« Ma consommation » est en tête de liste, suivie de vos clés et de leurs accès.")
camera.point(available.viewport(), available.visualItemRect(total).center())
camera.hold(3.0)
camera.say("Ajoutez-la à la sélection.")
camera.click(available.viewport(), available.visualItemRect(total).center(),
             action=lambda: dlg.consumer_selector._move(available, dlg.consumer_selector.selected.list, [total]), after=3.0)
tab(2, "De retour au Dashboard, demandez la semaine.", 1.0)
view("week", 1.0)
camera.say("La synthèse montre maintenant votre consommation.")
camera.hold(4.0)
camera.say("Le choix en haut permet de revenir à vos données sans réinterroger la plateforme.")
camera.click(dlg.summary.scope_buttons["producer"], after=3.5)

camera.say("Enfin, exportez les résultats.")
camera.point(dlg.summary.export_button)
camera.hold(1.4)
camera.click(dlg.summary.export_button, action=dlg.summary.export_button.click, after=0.8)

camera.say("")
camera.card = ("Documentation et tutoriels", ["ignf-xavier.github.io/qgis_gpf_stats"])
camera.hold(3.5)
camera.close()

if not BURN:
    camera.vtt(videos / "demo.vtt")
assert (WORK / "stats_demo.xlsx").exists(), "export absent"
print(f"{target} : {camera.frames / FPS:.0f} s, {target.stat().st_size / 1e6:.1f} Mo, {len([c for c in camera.cues if c[1]])} sous-titres")
