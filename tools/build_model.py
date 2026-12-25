"""Writes ``geoplateforme_usage_stats/models/rapport_des_usages.model3``, so that
the shipped model can be rebuilt after a change of the algorithms::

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

from qgis.core import (  # noqa: E402
    QgsApplication,
    QgsProcessingContext,
    QgsProcessingModelAlgorithm,
    QgsProcessingModelChildAlgorithm,
    QgsProcessingModelChildParameterSource,
    QgsProcessingModelOutput,
    QgsProcessingModelParameter,
    QgsProcessingParameterDateTime,
    QgsProcessingParameterEnum,
    QgsProcessingParameterString,
)
from qgis.PyQt.QtCore import QPointF, QRectF, Qt  # noqa: E402
from qgis.PyQt.QtGui import QColor, QFont, QImage, QPainter  # noqa: E402

app = QgsApplication([], True)
app.initQgis()
app.setFont(QFont("Segoe UI", 9))

from geoplateforme_usage_stats.automation.provider import register  # noqa: E402
from geoplateforme_usage_stats.core import automation  # noqa: E402

provider = register()

Source = QgsProcessingModelChildParameterSource
model = QgsProcessingModelAlgorithm("Rapport des usages", "")
model.helpContent()


def add_input(definition, x, y):
    component = QgsProcessingModelParameter(definition.name())
    component.setPosition(QPointF(x, y))
    component.setDescription(definition.description())
    model.addModelParameter(definition, component)


add_input(QgsProcessingParameterString("entrepots", "Entrepôt(s) (vide : tous)", optional=True), 140, 60)
add_input(QgsProcessingParameterEnum(
    "niveaux", "Niveaux", options=[label for _, label in automation.LEVELS], allowMultiple=True,
    defaultValue=[0, 1]), 380, 60)
add_input(QgsProcessingParameterEnum(
    "periode", "Période", options=[label for _, label in automation.PERIODS], defaultValue=1), 620, 60)
for name, label, x in (("premier_jour", "Premier jour (dates choisies)", 860),
                       ("dernier_jour", "Dernier jour (dates choisies)", 1100)):
    add_input(QgsProcessingParameterDateTime(name, label, type=QgsProcessingParameterDateTime.Date, optional=True),
              x, 60)


def child(identifier, algorithm, label, x, y, sources):
    step = QgsProcessingModelChildAlgorithm(algorithm)
    step.setChildId(identifier)
    step.setDescription(label)
    step.setPosition(QPointF(x, y))
    for name, source in sources.items():
        step.addParameterSources(name, [source])
    return step


model.addChildAlgorithm(child(
    "objets", "geoplateforme_stats:objets", "1. Lister les objets", 260, 240,
    {"ENTREPOTS": Source.fromModelParameter("entrepots"), "NIVEAUX": Source.fromModelParameter("niveaux")}))

stats = child(
    "statistiques", "geoplateforme_stats:statistiques", "2. Interroger les statistiques", 620, 380,
    {"OBJETS": Source.fromChildOutput("objets", "OBJETS"), "PERIODE": Source.fromModelParameter("periode"),
     "PREMIER_JOUR": Source.fromModelParameter("premier_jour"),
     "DERNIER_JOUR": Source.fromModelParameter("dernier_jour"), "PAS": Source.fromStaticValue(0)})


def add_outputs(step, *wanted):
    outputs = {}
    for output, key, label, x, y, mandatory in wanted:  # key: parameter name for scripts
        final = QgsProcessingModelOutput(key)
        final.setChildId(step.childId())
        final.setChildOutputName(output)
        final.setDescription(label)
        final.setPosition(QPointF(x, y))
        final.setMandatory(mandatory)
        outputs[key] = final
    step.setModelOutputs(outputs)
    model.addChildAlgorithm(step)


add_outputs(stats, ("RESULTATS", "resultats", "Bilan par objet", 260, 540, True),
            ("SERIE", "serie", "Chiffres par pas de temps", 520, 620, False))

export = child(
    "classeur", "geoplateforme_stats:exporter", "3. Écrire le classeur", 940, 520,
    {"RESULTATS": Source.fromChildOutput("statistiques", "RESULTATS"),
     "POINTS": Source.fromChildOutput("statistiques", "POINTS"), "PAS": Source.fromStaticValue(0),
     "PREFIXE": Source.fromStaticValue("stats_geoplateforme")})
add_outputs(export, ("XLSX", "classeur", "Classeur Excel", 940, 660, False))
model.updateDestinationParameters()
ORDER = ["entrepots", "niveaux", "periode", "premier_jour", "dernier_jour", "resultats", "serie", "classeur"]
destinations = {p.description(): p.name() for p in model.destinationParameterDefinitions()}
model.setParameterOrder(ORDER[:5] + [destinations[label] for label in
                                     ("Bilan par objet", "Chiffres par pas de temps", "Classeur Excel")])

model.setHelpContent({
    "ALG_DESC": "Rapport d'usage de la Géoplateforme : liste les objets des entrepôts choisis, interroge "
                "leurs statistiques sur la période et écrit le classeur Excel : indiquez un fichier dans "
                "« Classeur Excel » pour l'obtenir. La connexion est celle choisie dans le plugin.",
    "entrepots": "Noms séparés par des virgules. Vide : tous les entrepôts (plus long).",
    "niveaux": "Les niveaux se recouvrent : ne les additionnez pas entre eux.",
    "periode": "Calculée à chaque exécution : « Dernier mois complet » sert tous les mois.",
    "ALG_CREATOR": "Xavier Thauvin",
    "ALG_VERSION": "1.0",
})

target = ROOT / "geoplateforme_usage_stats" / "models" / "rapport_des_usages.model3"
target.parent.mkdir(exist_ok=True)
assert model.toFile(str(target)), "écriture impossible"

check = QgsProcessingModelAlgorithm()
assert check.fromFile(str(target))
ok, issues = check.validate()
assert ok, issues
assert [p.name() for p in check.parameterDefinitions()][:3] == ORDER[:3], "ordre des paramètres perdu"
print([p.name() for p in check.parameterDefinitions()])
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
