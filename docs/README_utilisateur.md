# Statistiques analytiques Géoplateforme — 7.8.1 — Guide utilisateur

## 1. Installation

1. Dans QGIS : **Extensions → Installer/Gérer les extensions → Installer depuis un ZIP**.
2. Sélectionnez `geoplateforme_usage_stats_plugin_7.8.1.zip`.
3. Activez l'extension. Un menu **Statistiques analytiques Géoplateforme** apparaît dans **Extensions**.

Prérequis : QGIS 3.40 ou supérieur (testé sur 3.40.4). Aucune dépendance à installer séparément (voir `DEPENDANCES.md`).

La fenêtre principale n'est pas modale : vous pouvez continuer à utiliser QGIS (canevas, autres panneaux, autres extensions) pendant qu'elle est ouverte. La fermer (bouton Fermer ou croix) la cache sans perdre son état — catalogue chargé, groupes, dernière interrogation — elle se réaffiche telle quelle via **Ouvrir…**.

## 2. Configurer l'authentification

Bouton **Connexion…** en haut de la fenêtre, ou **Extensions → Statistiques analytiques Géoplateforme → Configurer OAuth2…**

**Méthode recommandée** : installez d'abord l'extension *Géoplateforme* pour QGIS, configurez votre authentification dans cette extension (elle crée une configuration OAuth2 dans le gestionnaire d'authentification de QGIS, par exemple `geoplateforme_cfg`), puis sélectionnez cette configuration ici. Le jeton est ainsi géré et renouvelé par QGIS, sans rien saisir dans ce plugin.

Sélectionnez la configuration d'authentification OAuth2 QGIS à utiliser pour interroger `data.geopf.fr/api`. Le plugin ne stocke jamais de secret lui-même : il délègue entièrement à la configuration QGIS existante.

**Si le jeton a expiré ou ne fonctionne plus** : un chargement ou une interrogation qui échoue avec une erreur d'authentification (401/403) affiche désormais un bouton **« Configurer OAuth2… »** directement dans le message d'erreur. Choisir la même configuration ne la réautorise pas forcément à elle seule : utilisez l'icône crayon du sélecteur pour éditer/réautoriser la configuration, ou créez-en une nouvelle depuis les paramètres d'authentification de QGIS. Le cache local n'est jamais chargé automatiquement à l'ouverture, précisément pour ne pas masquer un jeton mort derrière un catalogue qui a l'air normal.

## 3. Charger le catalogue

Dans la fenêtre principale (**Ouvrir…**), le bouton **Actualiser** et son menu (la petite flèche) gèrent le catalogue ; la date du dernier chargement s'affiche à côté.

- **Actualiser** : affiche d'abord la liste (rapide) des datastores accessibles, pour choisir lesquels recharger — utile si votre compte appartient à de nombreuses communautés et que vous ne voulez pas attendre un chargement complet à chaque fois. Les permissions consommateur, elles, sont toujours actualisées. Le choix est mémorisé pour la prochaine fois. Le chargement lui-même s'affiche ensuite dans une fenêtre de progression qui montre l'étape en cours, le datastore traité, le nombre d'offerings/endpoints/permissions déjà récupérés, le temps écoulé et un bouton **Annuler**.
- **Reprendre le dernier chargement (sans réseau)** : réutilise le dernier catalogue chargé (stocké localement, horodaté). Un avertissement s'affiche si le cache a plus de 6 heures.
- **Vider le cache** : supprime le cache local.

Si un datastore échoue pendant le chargement, les autres continuent d'être traités ; un récapitulatif des erreurs s'affiche à la fin.

Le chargement tourne en tâche de fond : ni la fenêtre du plugin ni le reste de QGIS (canevas, autres panneaux, autres extensions) ne sont bloqués pendant ce temps. Fermer la fenêtre de progression annule aussi le chargement. Les boutons de chargement/interrogation se désactivent le temps d'une opération, pour éviter d'en lancer deux à la fois.

## 4. Composer des groupes d'offres

Le bouton **Composer les groupes…** n'est actif qu'une fois des offerings chargés (onglet Producteur). La fenêtre de composition propose :

- à gauche, la liste des groupes (Créer / Renommer / Supprimer / Dupliquer) ;
- à droite, une recherche texte, un filtre par datastore, un filtre par type de service, la liste des offerings avec cases à cocher, les boutons Tout cocher / Tout décocher / Cocher-Décocher les éléments visibles, et un compteur « N offre(s) sélectionnée(s) sur M ».

Un offering peut appartenir à plusieurs groupes. Si des groupes se chevauchent, un bandeau d'avertissement l'indique — **n'additionnez pas** les totaux de deux groupes qui partagent des offres sans vérifier ce recouvrement (le dashboard le rappelle aussi).

## 5. Sélectionner les objets à interroger

Deux onglets :

- **Consommateur** : vos permissions consommateur (`/users/me/permissions`), en liste simple avec recherche des deux côtés.
- **Producteur** : une arborescence à gauche, organisée par catégorie puis par datastore :
  - `👥 Groupes utilisateur` — chaque groupe peut être déplié pour prévisualiser les offres qu'il contient (lecture seule ici ; l'édition se fait dans **Composer les groupes…**) ;
  - `🔌 Endpoints` → par datastore ;
  - `🧩 Offerings` → par datastore ;
  - `🔑 Permissions producteur` → par datastore.

  Double-cliquer un objet le coche (préfixe `✓`, en gras) et l'ajoute à la liste de droite ; double-cliquer à nouveau (dans l'arbre ou dans la liste de droite) le retire. Les boutons `>>>` / `<<<` ne portent que sur ce qui est sélectionné (surligné) dans l'arbre ou la liste ; `>>` / `<<` portent sur tout ce qui est visible. La recherche filtre l'arbre en conservant la structure (une catégorie/datastore reste visible tant qu'au moins un de ses objets correspond) et porte aussi bien sur le nom, le datastore que sur le type de service. Le type de service (WFS, WMS-VECTOR, DOWNLOAD…) s'affiche entre crochets à côté du nom de chaque offering/endpoint/permission producteur, pour les distinguer sans avoir à survoler chacun. Les UUID restent en info-bulle.

**Pourquoi autant d'endpoints ?** Un datastore peut avoir une dizaine d'endpoints (un par service technique possible : WMTS, WFS, CSW, téléchargement, itinéraire…) même si peu d'offres y sont réellement raccordées — chaque endpoint affiche son usage réel entre parenthèses, par exemple `(4/10 offre(s) raccordée(s))`. La case **« Masquer les endpoints sans offre raccordée (usage = 0) »**, sous la liste de l'onglet Producteur, permet de ne garder que les endpoints réellement utilisés. Voir aussi le **Glossaire…** (en bas du panneau d'aide) pour la définition complète.

### Dashboard

L'onglet Dashboard a deux sous-onglets : **Synthèse** (semaine, mois, trimestre ou année, comparaison à la période précédente, contrôle de fiabilité) et **Détails** (filtres par niveau, groupe, entrepôt et type de service). Quand des objets sont sélectionnés des deux côtés, la synthèse propose **Mes données** ou **Ma consommation**. Le guide complet avec tutoriels est sur <https://ignf-xavier.github.io/qgis_gpf_stats/>.

### Consommation personnelle, clés et communautés

- Onglet **Consommateur** : **Ma consommation** (total de votre compte, tous services), chacune de vos **clés**, et chaque **accès** d'une clé (une offre au titre d'une permission), en plus des permissions.
- Onglet **Producteur** : **Communautés (total tous services)**, l'usage de tous les services diffusés par la communauté. Ce total correspond à la somme des endpoints. Au-delà de 30 jours, préférez-le à la somme des offres.

Ces niveaux se recouvrent (votre total contient vos clés, qui contiennent leurs accès) : ne les additionnez pas. Une communauté que vous n'avez pas le droit de consulter répond « Accès refusé ».

## 6. Choisir la période

Préréglages : 7 derniers jours, 30 derniers jours, 12 derniers mois ; semaine, mois, trimestre ou année en cours ; dernière semaine, dernier mois, dernier trimestre ou dernière année complète ; dates choisies. Le pas de temps du détail est choisi par l'API : **5 minutes** quand la période commence il y a moins de 30 jours environ, **un point par jour** au-delà. Le panneau indique lequel sera fourni. Une période longue qui va jusqu'à aujourd'hui est interrogée en deux fois : ses 29 derniers jours sont calculés à partir des données de 5 minutes, regroupées par jour.

## 7. Interroger et lire les résultats

Le bouton **Interroger la sélection**, intégré au panneau « Période et temporalité » (visible uniquement sur les onglets Consommateur et Producteur — Dashboard affiche des résultats déjà obtenus, Datastores n'a pas de notion de période), lance la requête en tâche de fond (l'interface reste utilisable), avec la même fenêtre de progression et un bouton Annuler.

La même période et les mêmes paramètres (détails temporels) sont appliqués à l'identique, qu'un objet interrogé vienne du périmètre Consommateur ou Producteur : `start`/`end`/`details` sont les mêmes paramètres transmis à chaque route Stats, quel que soit le type d'objet (permission, offering, endpoint).

L'onglet **Dashboard** se remplit automatiquement : indicateurs et graphiques, toujours calculés pour **un seul niveau d'analyse à la fois** (offerings, endpoints, permissions consommateur, permissions producteur ou groupes) — jamais additionnés entre eux. Le sélecteur « Niveau d'analyse » ne propose que les niveaux réellement interrogés : si vous n'avez sélectionné que des endpoints, seul « Endpoints » y apparaît.

Une ligne d'état au-dessus des graphiques rappelle en permanence les filtres actifs (« Niveau : … · Métrique : … · Regroupement : … · Groupe : … · Datastore : … · Type de service : … »). Les filtres Groupe / Datastore / Type de service se grisent automatiquement et repassent à « Tous » quand ils ne s'appliquent pas au niveau choisi (par exemple, le filtre Groupe n'a de sens qu'au niveau « Groupes utilisateur ») — survolez le filtre grisé pour voir pourquoi. Chaque graphique affiche aussi une légende d'une ligne expliquant précisément ce qu'il représente ; les graphiques « Répartition par datastore » et « Répartition par type de service » sont **toujours** calculés sur les offerings, quel que soit le niveau sélectionné (ils réagissent uniquement au filtre Groupe).

En bas du dashboard, **quatre graphiques d'évolution temporelle restent toujours visibles**, pour hits et volume transféré, quel que soit le niveau d'analyse choisi ci-dessus :
- évolution des offerings (une seule courbe, somme de tous les offerings interrogés) ;
- évolution par offering (une courbe par offering, limitée aux 15 plus gros par hits — voir « Top 15 offerings » pour le classement complet) ;
- évolution par groupe (une courbe par groupe — deux groupes qui partagent une offre se chevauchent, ne pas additionner leurs valeurs) ;
- évolution par datastore (une courbe par datastore).

Ces graphiques suivent le filtre Groupe mais pas les filtres Datastore/Type de service, comme les répartitions ci-dessus. Les mêmes huit graphiques figurent dans l'export XLSX (feuille Dashboard).

## 8. Exporter

Ces deux boutons (et le panneau Période dont ils dépendent) n'apparaissent que sur les onglets Consommateur, Producteur et Dashboard — ils exportent les résultats d'une interrogation, sans rapport avec l'onglet Datastores qui a son propre export (voir section 9).

Les fichiers sont écrits en arrière-plan ; un message annonce la fin.

- **Exporter CSV…** : choisissez un dossier et un préfixe ; le plugin écrit un fichier par angle d'analyse (synthèse, séries API brutes, séries analytiques, séries de groupes, contrôle de couverture, composition des groupes) — seuls les fichiers non vides sont écrits.
- **Exporter XLSX analytique…** : classeur à 10 feuilles (Dashboard, Synthese, Series_API, Series_analytiques, Series_groupes, Controle_couverture, Groupes, Periode, Journal_erreurs, **Glossaire**), directement exploitable dans Excel, avec graphiques intégrés. La feuille Dashboard n'affiche un indicateur, un tableau ou un graphique « Top 15 » pour un niveau que si ce niveau fait partie de la sélection interrogée — pas d'offerings sélectionnées, pas de tableau « Top 15 offerings ».

Un exemple généré à partir de données synthétiques est fourni : `samples/stats_geoplateforme_7_0_synthetic.xlsx`.

### Sans ouvrir la fenêtre

La boîte à outils de traitements propose, sous **Géoplateforme – statistiques**, les algorithmes du plugin et le modèle **Rapport des usages** : voir <https://ignf-xavier.github.io/qgis_gpf_stats/automatiser/>.

## Aide et glossaire

Le panneau d'aide, à droite, suit l'onglet affiché ; le bouton **Aide** le replie ou le rouvre. Son bouton **Glossaire…** ouvre une fenêtre non modale (elle reste ouverte pendant que vous continuez à utiliser le plugin) définissant offering, datastore, endpoint, permission producteur/consommateur, groupe utilisateur, niveau d'analyse, hits, volume transféré et les statuts de couverture. Le même contenu figure dans la feuille **Glossaire** de chaque export XLSX.

## 9. Onglet Datastores

Cet onglet donne, pour chaque datastore accessible, le stockage utilisé/quota (base de données, dépôts, annexes) et la liste des endpoints disponibles (type, visibilité, nombre d'offres raccordées, URLs) — informations issues de l'API Entrepôt (`GET /datastores/{id}`), indépendamment de toute interrogation de statistiques.

- **Actualiser la liste des datastores** : récupère la liste (rapide) des datastores accessibles ; le détail n'est pas encore chargé (colonnes « (non chargé) »).
- Cochez les datastores qui vous intéressent (recherche et Tout cocher/décocher disponibles), puis **Charger le détail des datastores cochés**. Chaque datastore coché peut prendre jusqu'à 30 secondes côté serveur ; ne cochez que ce dont vous avez besoin. Une erreur sur un datastore n'empêche pas de voir le détail des autres.
- Sélectionner une ligne affiche le détail complet (stockage par backend avec pourcentage utilisé, endpoints avec info-bulle listant leurs URLs) dans le panneau du bas.
- **Exporter le détail chargé (CSV)…** : écrit deux fichiers (`..._stockage.csv`, `..._endpoints.csv`) couvrant tous les datastores dont le détail a été chargé dans l'onglet — indépendant des exports de la section 8, qui portent sur les résultats d'une interrogation.

## 10. Lire le statut de couverture

Le plugin distingue explicitement :

- la période **demandée** (`requested_start`/`requested_end`) ;
- l'**activité observée** (`first_activity`/`last_activity`, `active_days_count`) — ce n'est pas une limite technique de l'API, seulement ce qui a été constaté ;
- l'**absence d'activité** (`no_usage`).

Statuts possibles : `complete_coverage`, `partial_coverage`, `no_temporal_detail`, `no_usage`, `not_connected`, `error`. Chaque ligne de la feuille `Controle_couverture` porte une interprétation en français (`coverage_interpretation`).

## 11. Enregistrer, relancer, partager

**Enregistrer la configuration…**, sous la sélection, garde les objets, la période, le détail temporel et les options sous un nom. Une période relative est recalculée à chaque lancement ; des dates choisies restent fixes.

Dans l'onglet **Mes configurations** : **Lancer** interroge aussitôt, **Modifier** recharge sans interroger (puis **Mettre à jour** ou **Enregistrer sous…**), un clic sur la carte la déplie, **⋯** permet d'exporter, renommer, dupliquer ou supprimer. **Exporter le fichier à partager…** et **Importer un fichier…** servent à transmettre un réglage ; vos clés et leurs accès n'y figurent pas. **Exporter en modèle Processing (.model3)…** produit un modèle dont la période et les dates restent modifiables.

## 12. Migration depuis la version 6.1.0

Vos groupes 6.1.0 sont repris automatiquement au premier chargement (voir `MIGRATION_6.1_VERS_7.0.md`) — aucune action requise.
