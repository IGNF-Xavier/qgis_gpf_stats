"""Builds the Processing model « objects → statistics → workbook »: the one
shipped with the plugin, and those exported from a saved configuration."""
from __future__ import annotations

from datetime import datetime

from qgis.core import (
    QgsProcessingModelAlgorithm,
    QgsProcessingModelChildAlgorithm,
    QgsProcessingModelChildParameterSource,
    QgsProcessingModelOutput,
    QgsProcessingModelParameter,
    QgsProcessingParameterDateTime,
    QgsProcessingParameterEnum,
    QgsProcessingParameterString,
)
from qgis.PyQt.QtCore import QPointF

from ..core import automation, saved_config
from .common import PROVIDER

GROUP = "Géoplateforme"
CUSTOM = [key for key, _ in automation.PERIODS].index("custom")
AUTHOR = "Xavier Thauvin"
Source = QgsProcessingModelChildParameterSource


def build(name: str, *, description: str, levels=(0, 1), datastores: str = "", selection: str = "",
          period: int = 1, first_day: str = "", last_day: str = "", grain: int = 0, details: bool = True,
          choose_objects: bool = True) -> QgsProcessingModelAlgorithm:
    """With ``choose_objects``, the datastores and levels are inputs of the
    model; otherwise the objects of ``selection`` are fixed inside it. The
    period and the workbook are always chosen at run time."""
    model = QgsProcessingModelAlgorithm(name, GROUP)

    def add_input(definition, x):
        component = QgsProcessingModelParameter(definition.name())
        component.setPosition(QPointF(x, 60))
        component.setDescription(definition.description())
        model.addModelParameter(definition, component)

    if choose_objects:
        add_input(QgsProcessingParameterString("entrepots", "Entrepôt(s) (vide : tous)", optional=True), 140)
        add_input(QgsProcessingParameterEnum(
            "niveaux", "Niveaux", options=[label for _, label in automation.LEVELS], allowMultiple=True,
            defaultValue=list(levels)), 380)
    add_input(QgsProcessingParameterEnum(
        "periode", "Période", options=[label for _, label in automation.PERIODS], defaultValue=period), 620)
    fixed_dates = period == CUSTOM
    hint = "avec « Dates choisies »" if fixed_dates else "facultatif : remplace la période"
    for parameter, label, value, x in (("premier_jour", f"Premier jour ({hint})", first_day, 860),
                                       ("dernier_jour", f"Dernier jour ({hint})", last_day, 1100)):
        add_input(QgsProcessingParameterDateTime(
            parameter, label, type=QgsProcessingParameterDateTime.Date, optional=True,
            defaultValue=value or None), x)

    def step(identifier, algorithm, label, x, y, sources, outputs=()):
        child = QgsProcessingModelChildAlgorithm(f"{PROVIDER}:{algorithm}")
        child.setChildId(identifier)
        child.setDescription(label)
        child.setPosition(QPointF(x, y))
        for parameter, source in sources.items():
            child.addParameterSources(parameter, [source])
        finals = {}
        for output, key, title, out_x, out_y, mandatory in outputs:  # key: parameter name for scripts
            final = QgsProcessingModelOutput(key)
            final.setChildId(identifier)
            final.setChildOutputName(output)
            final.setDescription(title)
            final.setPosition(QPointF(out_x, out_y))
            final.setMandatory(mandatory)
            finals[key] = final
        child.setModelOutputs(finals)
        model.addChildAlgorithm(child)

    if choose_objects:
        objects = {"ENTREPOTS": Source.fromModelParameter("entrepots"),
                   "NIVEAUX": Source.fromModelParameter("niveaux")}
    else:
        objects = {"ENTREPOTS": Source.fromStaticValue(datastores),
                   "NIVEAUX": Source.fromStaticValue(list(levels)),
                   "SELECTION": Source.fromStaticValue(selection)}
    def chosen(parameter, value, unset):
        """The model's input, or ``value`` when a script leaves it out: QGIS only
        applies the default of a model's input in its dialog."""
        if value in (unset, ""):
            return Source.fromModelParameter(parameter)
        fallback = f"'{value}'" if isinstance(value, str) else value
        return Source.fromExpression(f"coalesce(@{parameter}, {fallback})")

    def day(parameter, value):
        """Filled days replace the period. A model saved with fixed dates shows
        them in its dialog: choosing a relative period must then drop them."""
        if not fixed_dates:
            return Source.fromModelParameter(parameter)
        return Source.fromExpression(
            f"if(coalesce(@periode, {CUSTOM}) = {CUSTOM}, coalesce(@{parameter}, '{value}'), NULL)")

    step("objets", "objets", "1. Lister les objets", 260, 240, objects)
    step("statistiques", "statistiques", "2. Interroger les statistiques", 620, 380, {
        "OBJETS": Source.fromChildOutput("objets", "OBJETS"),
        "PERIODE": chosen("periode", period, 1),  # 1: the algorithm's own default
        "PREMIER_JOUR": day("premier_jour", first_day),
        "DERNIER_JOUR": day("dernier_jour", last_day),
        "PAS": Source.fromStaticValue(grain),
        "DETAILS": Source.fromStaticValue(details),
    }, (("RESULTATS", "resultats", "Bilan par objet", 260, 540, True),
        ("SERIE", "serie", "Chiffres par pas de temps", 520, 620, False)))
    step("classeur", "exporter", "3. Écrire le classeur", 940, 520, {
        "RESULTATS": Source.fromChildOutput("statistiques", "RESULTATS"),
        "POINTS": Source.fromChildOutput("statistiques", "POINTS"),
        "PAS": Source.fromStaticValue(grain),
        "PREFIXE": Source.fromStaticValue("stats_geoplateforme"),
    }, (("XLSX", "classeur", "Classeur Excel", 940, 660, False),))
    model.updateDestinationParameters()

    destinations = {p.description(): p.name() for p in model.destinationParameterDefinitions()}
    inputs = ["entrepots", "niveaux"] if choose_objects else []
    model.setParameterOrder(inputs + ["periode", "premier_jour", "dernier_jour"] + [
        destinations[title] for title in ("Bilan par objet", "Chiffres par pas de temps", "Classeur Excel")])
    help_content = {
        "ALG_DESC": description,
        "periode": (
            f"Enregistrée avec des dates fixes, du {first_day} au {last_day} : modifiez les deux jours "
            "ci-dessous, ou choisissez une période relative (les dates sont alors ignorées)."
            if fixed_dates else
            "Calculée à chaque exécution : « Dernier mois complet » sert tous les mois. Pour d'autres dates, "
            "remplissez le premier et le dernier jour."),
        "ALG_CREATOR": AUTHOR,
        "ALG_VERSION": "1.0",
    }
    if choose_objects:
        help_content["entrepots"] = "Noms séparés par des virgules. Vide : tous les entrepôts (plus long)."
        help_content["niveaux"] = "Les niveaux se recouvrent : ne les additionnez pas entre eux."
    model.setHelpContent(help_content)
    return model


def shipped() -> QgsProcessingModelAlgorithm:
    return build("Rapport des usages", description=(
        "Rapport d'usage de la Géoplateforme : liste les objets des entrepôts choisis, interroge leurs "
        "statistiques sur la période et écrit le classeur Excel : indiquez un fichier dans « Classeur Excel » "
        "pour l'obtenir. La connexion est celle choisie dans le plugin."))


def from_config(config: saved_config.SavedConfig, groups, catalog_ids: set) -> QgsProcessingModelAlgorithm:
    settings = saved_config.model_settings(config, groups, catalog_ids)
    labels = [entry["label"] for entry in config.objects]
    listed = ", ".join(labels[:15]) + (f"… ({len(labels)} au total)" if len(labels) > 15 else "")
    note = (" Les groupes sont remplacés par les offres qu'ils contenaient à l'export."
            if any(entry["kind"] == saved_config.USER_GROUP for entry in config.objects) else "")
    description = (
        f"Configuration « {config.name} », exportée le {datetime.now():%d/%m/%Y}. Objets interrogés : {listed}."
        f"{note} Indiquez un fichier dans « Classeur Excel » pour obtenir le classeur. La connexion est celle "
        "choisie dans le plugin.")
    return build(config.name, description=description, choose_objects=False, **settings)
