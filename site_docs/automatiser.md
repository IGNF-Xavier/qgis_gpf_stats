# Automatiser avec Processing

Depuis la version 7.7.0, le plugin est bâti sur des **algorithmes Processing**. La fenêtre les utilise elle-même : ce que vous lancez depuis la boîte à outils et ce que vous voyez à l'écran passent par le même code.

Vous les trouvez dans la **boîte à outils de traitements**, sous **Géoplateforme – statistiques**.

!!! note "Avant la première exécution"
    Choisissez une fois la connexion dans le plugin (**Connexion…**). Les algorithmes et le modèle utilisent ce réglage ; aucun identifiant n'est enregistré dans le modèle.

## Le modèle « Rapport des usages »

Il enchaîne trois étapes : lister les objets, interroger les statistiques, écrire le classeur Excel.

![Schéma du modèle](images/modele.png)

![Boîte de dialogue du modèle](images/modele-dialogue.png)

| Réglage | Ce qu'il fait |
|---|---|
| **Entrepôt(s)** | noms séparés par des virgules ; vide pour tous (plus long) |
| **Niveaux** | total de l'entrepôt et services par défaut ; offres, permissions, clés… au choix |
| **Période** | dernière semaine, dernier mois, dernier trimestre ou dernière année complète ; semaine, mois, trimestre ou année en cours ; 7 ou 30 derniers jours, 12 derniers mois, dates choisies |
| **Premier et dernier jour** | facultatifs : remplis, ils remplacent la période |

| Résultat | Contenu |
|---|---|
| **Classeur Excel** | le classeur du plugin, avec ses graphiques. Indiquez un fichier : sans lui, aucun classeur n'est écrit |
| **Bilan par objet** | une ligne par objet : requêtes (`hits`), volume en octets (`data_transfer`), statut |
| **Chiffres par pas de temps** | une ligne par objet et par jour, semaine ou mois |

Sans accès à un entrepôt, pour suivre votre propre usage, réglez **Niveaux** sur « Ma consommation (total) ».

La période est calculée **à chaque exécution** : un modèle réglé sur « Dernier mois complet » donne toujours le mois écoulé, sans rien changer.

!!! warning "Les niveaux se recouvrent"
    Le total d'un entrepôt contient déjà ses services, et un service contient ses offres. N'additionnez pas des lignes de niveaux différents (colonne `kind`).

Les jours sont comptés en temps universel. Voir aussi [Comprendre les chiffres](chiffres.md).

## Rejouer un réglage de la fenêtre

Deux façons de refaire, sans la fenêtre, ce que vous avez [enregistré](configurations.md) :

**L'algorithme « Lancer une configuration enregistrée »** prend le nom d'une configuration, ou le fichier qu'on vous a transmis. La période et les deux jours sont facultatifs : vides, ceux de la configuration s'appliquent. Les résultats sont les mêmes que ci-dessus, avec un classeur Excel si vous indiquez un fichier.

**Le modèle exporté** (**⋯ → Exporter en modèle Processing (.model3)…**) contient les objets ; seules la période, les dates et les sorties sont demandées. Il ne dépend plus de la configuration : la renommer ou la supprimer ne le change pas. Les groupes y sont remplacés par les offres qu'ils contenaient à l'export.

```python
processing.run("geoplateforme_stats:configuration", {
    "CONFIGURATION": "Rapport mensuel",
    "RESULTATS": "C:/rapports/bilan.csv",
    "XLSX": "C:/rapports/usages.xlsx",
})
```

## Depuis la console Python

```python
import processing

processing.run("geoplateforme_stats:Rapport des usages", {
    "entrepots": "Mon entrepôt",           # vide : tous
    "niveaux": [0, 1],                     # 0 total, 1 services, 2 offres
    "periode": 1,                          # 0 semaine, 1 mois, 2 trimestre, 3 année
    "classeur_excel": "C:/rapports/usages.xlsx",
    "bilan_par_objet": "C:/rapports/bilan.csv",
    "chiffres_par_pas_de_temps": "C:/rapports/chiffres.csv",
})
```

Le dossier de destination doit exister. Une boucle sur cet appel produit par exemple un classeur par entrepôt.

## Adapter le modèle

1. Téléchargez [`rapport_des_usages.model3`](https://github.com/IGNF-Xavier/qgis_gpf_stats/releases/latest/download/rapport_des_usages.model3).
2. Dans la boîte à outils de traitements, ouvrez le menu **Modèles** (en haut) puis **Ajouter un modèle à la boîte à outils…**.
3. Le modèle apparaît sous **Modèles** ; un clic droit permet de le modifier.

Exemple : pour ne garder que les offres WFS, réglez **Niveaux** sur « Offres » et insérez **Extraire par expression** entre les étapes 1 et 2, avec l'expression :

```
"service_type" = 'WFS'
```

## Les algorithmes

| Algorithme (identifiant) | Entrée | Sortie |
|---|---|---|
| Lister les objets interrogeables (`geoplateforme_stats:objets`) | entrepôts, niveaux | table des objets |
| Lancer une configuration enregistrée (`geoplateforme_stats:configuration`) | nom ou fichier, période facultative | bilan par objet, série, classeur Excel |
| Statistiques d'usage (`geoplateforme_stats:statistiques`) | table des objets, période | bilan par objet, série, détail fourni par la plateforme |
| Exporter les résultats (`geoplateforme_stats:exporter`) | bilan, détail | classeur Excel, fichiers CSV |
| Lister les entrepôts et leur stockage (`geoplateforme_stats:entrepots`) | entrepôts | entrepôts, stockage, services |
| Exporter les entrepôts (`geoplateforme_stats:exporter_entrepots`) | les trois tables précédentes | fichiers CSV |

Les tables produites sont des couches sans géométrie : vous pouvez les filtrer, les joindre ou les enregistrer avec les outils habituels de QGIS. L'aide de chaque algorithme est affichée à droite de sa boîte de dialogue.

!!! tip "Groupes d'offres"
    Les groupes composés dans le plugin sont repris dans le classeur et les CSV produits par les algorithmes.
