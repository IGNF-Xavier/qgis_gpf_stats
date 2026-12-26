"""Texts of the window's side help, one topic per tab.

``<b>…</b>`` is kept for what can be read on screen (buttons, fields, tabs):
a test checks that each of these labels still exists in the interface.
"""
from __future__ import annotations

_BACKGROUND = (
    "<p>Les appels à la plateforme et les exports se font en arrière-plan : QGIS reste utilisable, "
    "et une opération longue peut être annulée.</p>"
)

_PERIOD = """
<h4>Période</h4>
<ul>
<li><b>Préréglage</b> : une période glissante, en cours ou complète. Saisir <b>Début</b> ou <b>Fin</b>
à la main la rend personnalisée.</li>
<li>Le détail est fourni au pas de 5 minutes si la période commence il y a moins de 30 jours environ,
sinon à un point par jour.</li>
<li>Au-delà de 30 jours, pour un total, préférez les endpoints ou la communauté à la somme des offres.</li>
<li>Décochez <b>Demander les détails temporels</b> pour n'obtenir que les totaux.</li>
</ul>
"""

_SELECTION = """
<li>Faites passer les objets à droite : double-clic, <b>&gt;&gt;&gt;</b> pour ceux surlignés
(<b>Ctrl</b> ou <b>Maj</b> pour en surligner plusieurs), <b>&gt;&gt;</b> pour tout.</li>
<li>Réglez la période, puis <b>Interroger la sélection</b>.</li>
<li>Pour retrouver ce réglage plus tard : <b>Enregistrer la configuration…</b></li>
"""

TOPICS = {
    "configs": ("Mes configurations", """
<p>Vos réglages enregistrés : objets, période et détail, à relancer en un clic.</p>
<h4>Sur chaque carte</h4>
<ul>
<li><b>Lancer</b> : recharge tout et interroge aussitôt.</li>
<li><b>Modifier</b> : recharge tout sans interroger. Changez ce que vous voulez, puis
<b>Mettre à jour</b> ou <b>Enregistrer sous…</b></li>
<li>Un clic sur la carte la déplie : période, entrepôts, services et données concernées.</li>
<li>Le bouton <b>⋯</b> : exporter, renommer, dupliquer, supprimer.</li>
</ul>
<h4>Partager</h4>
<ul>
<li><b>Exporter le fichier à partager…</b> puis, chez la personne qui le reçoit,
<b>Importer un fichier…</b></li>
<li>Vos clés et leurs accès sont personnels : ils ne sont pas mis dans le fichier.</li>
</ul>
<h4>Automatiser</h4>
<ul>
<li><b>Exporter en modèle Processing (.model3)…</b> : les dates restent modifiables.</li>
<li>Boîte à outils : « Lancer une configuration enregistrée ».</li>
</ul>
"""),
    "consumer": ("Consommateur", """
<p>Ce que <i>vous</i> consommez : votre total, vos clés, leurs accès et vos permissions.</p>
<h4>Comment faire</h4>
<ol>
<li>Si la liste est vide, cliquez sur <b>Actualiser</b> en haut à gauche.</li>
""" + _SELECTION + """
</ol>
<p><b>Ma consommation</b> contient déjà l'usage de vos clés : ne les additionnez pas.</p>
""" + _PERIOD + _BACKGROUND + """
<p>En Processing : « Lister les objets interrogeables », puis « Statistiques d'usage ».</p>
"""),
    "producer": ("Producteur", """
<p>L'usage de ce que vous diffusez : communautés, endpoints, offres, permissions et groupes.</p>
<h4>Comment faire</h4>
<ol>
<li>Si la liste est vide, cliquez sur <b>Actualiser</b> en haut à gauche.</li>
""" + _SELECTION + """
</ol>
<h4>À savoir</h4>
<ul>
<li><b>Composer les groupes…</b> réunit des offres sous un nom ; le groupe reste dans votre QGIS.</li>
<li><b>Masquer les endpoints sans offre raccordée (usage = 0)</b> raccourcit la liste.</li>
</ul>
""" + _PERIOD + _BACKGROUND + """
<p>En Processing : « Lister les objets interrogeables », puis « Statistiques d'usage ».</p>
"""),
    "summary": ("Dashboard · Synthèse", """
<p>L'essentiel de la dernière interrogation, comparé à la période précédente.</p>
<ul>
<li><b>Semaine</b>, <b>Mois</b>, <b>Trimestre</b>, <b>Année</b> : interrogent la sélection sur cette période ;
<b>◀</b> et <b>▶</b> passent à la précédente ou à la suivante.</li>
<li><b>Autre période…</b> ramène à la sélection.</li>
<li><b>Voir le tableau</b> donne les chiffres du graphique ; <b>Voir le volume</b> remplace les requêtes
par les octets transférés.</li>
<li><b>Mes données</b> et <b>Ma consommation</b> ne sont jamais mélangées.</li>
<li><b>Exporter les résultats (XLSX)</b> : le classeur complet.</li>
</ul>
""" + _BACKGROUND),
    "details": ("Dashboard · Détails", """
<p>Les résultats niveau par niveau : offres, endpoints, permissions, groupes, clés…</p>
<ul>
<li><b>Niveau d'analyse</b> : un seul à la fois, car ces niveaux se recouvrent.</li>
<li><b>Métrique</b> et <b>Regroupement</b> : ce qui est tracé, et avec quel pas.</li>
<li><b>Groupe</b>, <b>Datastore</b>, <b>Type de service</b> : filtres, grisés quand ils n'ont pas de sens
pour le niveau choisi.</li>
<li><b>Exporter CSV…</b> et <b>Exporter XLSX analytique…</b> portent sur la dernière interrogation.</li>
</ul>
""" + _BACKGROUND + """
<p>En Processing : « Exporter les résultats (Excel, CSV) ».</p>
"""),
    "datastores": ("Datastores", """
<p>Le stockage, les quotas et les endpoints de vos entrepôts. Aucune période ici.</p>
<ol>
<li><b>Actualiser la liste des datastores</b>.</li>
<li>Cochez ceux qui vous intéressent, puis <b>Charger le détail des datastores cochés</b>
(jusqu'à 30 secondes par entrepôt).</li>
<li>Cliquez sur une ligne pour voir son détail.</li>
<li><b>Exporter le détail chargé (CSV)…</b></li>
</ol>
<p>Une ligne orange approche de son quota (90 %), une ligne rouge l'a atteint.</p>
""" + _BACKGROUND + """
<p>En Processing : « Lister les entrepôts et leur stockage », « Exporter les entrepôts (CSV) ».</p>
"""),
}
