# Enregistrer, relancer, partager

Une **configuration** garde sous un nom les objets choisis, la période, le détail temporel et les options. Vous la réglez une fois, puis vous la relancez depuis l'onglet **Mes configurations**.

<video controls preload="metadata" poster="../images/configurations.png" style="width: 100%; height: auto;">
  <source src="../videos/configurations.mp4" type="video/mp4">
  <track src="../videos/configurations.vtt" kind="subtitles" srclang="fr" label="Français" default>
  Votre navigateur ne lit pas la vidéo : <a href="../videos/configurations.mp4">téléchargez-la</a>.
</video>

La vidéo est sans son, avec des sous-titres en français. Elle montre des données fictives.

## Enregistrer

1. Choisissez vos objets dans **Consommateur** ou **Producteur**.
2. Réglez la période et le détail sous la sélection.
3. Cliquez sur **Enregistrer la configuration…** et donnez un nom.

La boîte de dialogue dit comment la période sera comprise :

| Préréglage | Au lancement suivant |
|---|---|
| une période telle que **Dernier mois complet** ou **7 derniers jours** | recalculée à partir du jour du lancement |
| **Dates choisies** | les mêmes dates |

Les configurations sont enregistrées dans votre profil QGIS, pas sur la plateforme.

## Relancer

![La liste des configurations, une carte dépliée](images/configurations.png)

| Sur la carte | Effet |
|---|---|
| **Lancer** | recharge tout et interroge aussitôt ; la synthèse s'affiche |
| **Modifier** | recharge tout sans interroger |
| un clic sur la carte | la déplie : période, détail temporel, entrepôts, services et données concernées |
| **⋯** | exporter, renommer, dupliquer, supprimer |

Si le catalogue n'est pas chargé, le plugin le charge pour les entrepôts concernés. Un objet disparu, ou auquel vous n'avez plus accès, est signalé et les autres sont chargés.

## Modifier

Après **Modifier**, changez ce que vous voulez : la mention **modifiée** apparaît. **Mettre à jour** remplace la configuration, **Enregistrer sous…** en crée une autre.

![Une configuration chargée puis modifiée](images/configuration-modifiee.png)

## Partager avec quelqu'un

1. Sur la carte, **⋯** puis **Exporter le fichier à partager…**.
2. La personne qui le reçoit clique sur **Importer un fichier…** dans **Mes configurations**.

Le fichier (`.json`) contient les objets, la période, les options et la composition des groupes utilisés. Il ne contient aucun identifiant de connexion.

!!! note "Ce qui n'est pas partagé"
    Vos clés et leurs accès sont propres à votre compte : ils ne sont pas mis dans le fichier, et le message d'export vous dit combien ont été retirés. La personne qui importe ne verra que les objets auxquels son propre compte a accès.

## Automatiser

- **⋯** puis **Exporter en modèle Processing (.model3)…** produit un modèle qui contient les objets ; la période et les dates restent modifiables à l'exécution. Il est prévu pour votre compte : pour transmettre un réglage à quelqu'un, préférez le fichier à partager.
- L'algorithme **Lancer une configuration enregistrée** refait la même interrogation depuis la boîte à outils.

Détails dans [Automatiser](automatiser.md).
