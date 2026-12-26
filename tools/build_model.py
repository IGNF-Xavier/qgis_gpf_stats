"""Writes ``geoplateforme_usage_stats/models/rapport_des_usages.model3``, so that
the shipped model can be rebuilt after a change of the algorithms or of
``automation/model_builder.py``::

    python-qgis-ltr.bat tools/build_model.py [diagram.png]

With a path, also draws the diagram of the model (documentation).
"""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
sys.path.insert(0, str(ROOT))

from qgis.core import QgsApplication, QgsProcessingContext, QgsProcessingModelAlgorithm  # noqa: E402
from qgis.PyQt.QtCore import QRectF, Qt  # noqa: E402
from qgis.PyQt.QtGui import QColor, QFont, QImage, QPainter  # noqa: E402

app = QgsApplication([], True)
app.initQgis()
app.setFont(QFont("Segoe UI", 9))

from geoplateforme_usage_stats.automation import model_builder  # noqa: E402
from geoplateforme_usage_stats.automation.provider import register  # noqa: E402

provider = register()
target = ROOT / "geoplateforme_usage_stats" / "models" / "rapport_des_usages.model3"
target.parent.mkdir(exist_ok=True)
assert model_builder.shipped().toFile(str(target)), "écriture impossible"

check = QgsProcessingModelAlgorithm()
assert check.fromFile(str(target))
ok, issues = check.validate()
assert ok, issues
assert [p.name() for p in check.parameterDefinitions()][:3] == ["entrepots", "niveaux", "periode"]
print(f"{target} : {len(check.childAlgorithms())} étapes, {len(check.parameterDefinitions())} paramètres")

if len(sys.argv) > 1:
    from qgis.gui import QgsModelGraphicsScene

    check.setSourceProvider(provider) if hasattr(check, "setSourceProvider") else None
    scene = QgsModelGraphicsScene()
    scene.setModel(check) if hasattr(scene, "setModel") else None
    scene.createItems(check, QgsProcessingContext())
    bounds = scene.itemsBoundingRect().adjusted(-20, -20, 20, 20)
    scale = 1.5
    image = QImage(int(bounds.width() * scale), int(bounds.height() * scale), QImage.Format.Format_ARGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
    scene.render(painter, QRectF(image.rect()), bounds, Qt.AspectRatioMode.KeepAspectRatio)
    painter.end()
    assert image.save(sys.argv[1])
    print("diagramme", image.width(), "x", image.height())
