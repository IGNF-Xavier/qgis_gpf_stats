# Statistiques Géoplateforme pour QGIS

Ce plugin affiche les statistiques d'usage de la Géoplateforme dans QGIS : ce que vous consommez, et ce que consomment vos données.

## La démonstration

<style>
  /* subtitles stay small enough to fit the band under the plugin window */
  video::cue { font-size: clamp(11px, 1.6vw, 17px); }
  video:fullscreen::cue { font-size: 2.6vh; }
</style>

<video controls preload="metadata" poster="images/synthese.png" style="width: 100%; height: auto;">
  <source src="videos/demo.mp4" type="video/mp4">
  <track src="videos/demo.vtt" kind="subtitles" srclang="fr" label="Français" default>
  Votre navigateur ne lit pas la vidéo : <a href="videos/demo.mp4">téléchargez-la</a>.
</video>

La vidéo est sans son, avec des sous-titres en français.

Une seconde vidéo montre comment [enregistrer, relancer et partager un réglage](configurations.md).

*Les vidéos et les captures de ce site montrent des données fictives.*

## Ce que vous pouvez faire

| Vous êtes | Vous voulez savoir | Commencez par |
|---|---|---|
| Utilisateur de services | combien vous consommez, par clé et par accès | [Suivre ma consommation](tutoriel-consommation.md) |
| Producteur de données | si vos données sont utilisées, et par quels services | [Un rapport mensuel](tutoriel-rapport.md) |
| Chargé de produit | comparer des périodes et regrouper des offres | [Regrouper des offres](tutoriel-groupes.md) |
| Tout profil | retrouver un réglage et le relancer en un clic | [Mes configurations](configurations.md) |
| Tout profil | refaire le même rapport sans repasser par la fenêtre | [Automatiser](automatiser.md) |

## Compatibilité

QGIS 3.44 (Qt 5) et 4.4 (Qt 6). Le plugin n'utilise que ce qui est livré avec QGIS : rien d'autre à installer.
