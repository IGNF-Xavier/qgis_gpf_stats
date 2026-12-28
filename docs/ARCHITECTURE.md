# Architecture — 7.8.1

## Objectif de la réécriture

La version 6.1.0 tenait dans 3 fichiers (`main.py` 236 lignes, `plugin.py`, `xlsx_export.py`) écrits dans un style très dense, tout synchrone (chaque appel réseau bloque l'UI via une boucle d'événements locale), sans progression, sans dashboard, avec un éditeur de groupes minimal. La logique elle-même (pagination, retries, construction du catalogue, classification de couverture, agrégation, structure des exports) était correcte et a été **conservée** ; elle a été extraite dans des modules purs, puis enrichie et connectée à une couche asynchrone et à une UI plus complète.

## Découpage en modules

```
geoplateforme_usage_stats/
├── core/            pur Python, sans Qt ni QGIS — testable avec pytest seul
│   ├── models.py            dataclasses (CatalogItem, Group, StatsResult, PeriodConfig, SeriesRow, ...)
│   ├── period_service.py    préréglages de période, ISO, pas de temps fourni par l'API
│   ├── group_service.py     CRUD groupes, persistance (via un GroupStore injecté), migration 6.1.0
│   ├── cache_service.py     cache catalogue horodaté (via un CacheStore injecté)
│   ├── coverage_service.py  classification de couverture temporelle (section 4)
│   ├── aggregation_service.py  reclassement jour/semaine/mois, séries par groupe/datastore/type
│   ├── dashboard_service.py    KPI et données de graphiques, isolés par niveau d'analyse
│   └── export_context.py       assemble tout ce qui précède en lignes prêtes à exporter
│
├── net/             logique réseau, Transport injecté (seul qgis_transport.py importe qgis)
│   ├── api_client.py        pagination, retry/backoff, mapping des codes HTTP
│   ├── catalog_service.py   construit le catalogue (routes Entrepôt), isole les erreurs par datastore ;
│   │                        expose aussi `list_datastore_refs()` (liste rapide, `GET /users/me`) et un
│   │                        filtre optionnel de datastores pour `build_catalog()`
│   ├── datastore_info_service.py  détail par datastore (stockage, endpoints) pour l'onglet Datastores,
│   │                               isole les erreurs par datastore (route lente, 10-30s)
│   ├── stats_service.py     interroge les routes Stats, isole les erreurs par objet
│   ├── qgis_transport.py    QgsNetworkAccessManager + gestionnaire d'authentification QGIS
│   └── progress.py          vocabulaire d'événements de progression partagé
│
├── automation/      algorithmes Processing : le seul chemin vers l'API et vers les exports
│   ├── provider.py          fournisseur « geoplateforme_stats », charge aussi models/*.model3
│   ├── common.py            client d'API, progression, lecture/écriture des tables, run()
│   ├── list_objects.py      « objets »
│   ├── usage_stats.py       « statistiques »
│   ├── datastores.py        « entrepots »
│   └── exports.py           « exporter », « exporter_entrepots »
│
├── models/          rapport_des_usages.model3, construit par tools/build_model.py
│
├── workers/
│   └── tasks.py       QgsTask qui exécutent les algorithmes hors thread UI
│
├── exporters/
│   ├── csv_exporter.py      6 exports CSV nommés
│   ├── xlsx_exporter.py     classeur à 10 feuilles avec graphiques (openpyxl)
│   └── datastore_csv_exporter.py  export dédié à l'onglet Datastores (stockage, endpoints),
│                                  indépendant de toute interrogation/période
│
├── charts/
│   └── chart_widgets.py     Qt Charts si disponible, sinon rendu QPainter de repli
│
├── ui/               Qt/QGIS uniquement — orchestration, aucune logique métier propre
│   ├── main_dialog.py, group_editor.py, dual_selector.py (onglet Consommateur),
│   │   producer_tree_selector.py (onglet Producteur : arborescence catégorie → datastore),
│   │   datastore_info_tab.py (onglet Datastores), datastore_selection_dialog.py
│   │   (choix des datastores avant « Actualiser depuis l'API »),
│   │   period_panel.py, progress_dialog.py, dashboard_widget.py, glossary_dialog.py,
│   │   settings_dialog.py, settings_store.py
│
├── vendor/           openpyxl + et_xmlfile vendorisés (repli si openpyxl absent du système)
├── plugin.py, __init__.py, metadata.txt
```

Depuis la 7.6.0 : `core/summary_service.py` et `core/formatting.py` (données de la synthèse), `net/summary_queries.py` (requêtes complémentaires : référence, période précédente, agrégats journaliers), `ui/summary_widget.py` et `charts/summary_charts.py` (dessin `QPainter`, sans Qt Charts). La documentation publiée est dans `site_docs/` (MkDocs, déployée sur `gh-pages`).

## Un seul chemin : les algorithmes Processing

Depuis la 7.7.0, la fenêtre n'appelle plus `net/` elle-même. Chaque action exécute un algorithme : ce qui est vu à l'écran, lancé depuis la boîte à outils ou enchaîné dans un modèle passe par le même code. Une correction ou un champ ajouté vaut pour les trois.

- `core/tables.py` définit une seule fois les colonnes échangées et la conversion vers les objets affichés.
- `core/automation.py` contient les périodes relatives, les niveaux, le choix des entrepôts et la série. **L'ordre des listes `PERIODS`, `LEVELS` et `GRAINS` ne doit pas changer** : les modèles enregistrés retiennent des rangs. Ajouter à la fin.
- Les noms d'algorithmes et de paramètres sont utilisés par les modèles et les scripts des utilisateurs : ne pas les renommer.
- `automation/common.make_client()` est l'unique point de création du client : les essais le remplacent par une plateforme simulée.

Les calculs propres à l'affichage (comparaisons de la synthèse, filtres du dashboard) restent dans `core/`.

## Configurations enregistrées (7.8.0)

- `core/saved_config.py` : ce qu'est une configuration, son stockage (`QgsSettings`, derrière un magasin injecté), ce que la liste en affiche, le format du fichier partagé (sans clés ni accès) et la traduction en réglages de modèle.
- `automation/run_config.py` (« configuration ») ne fait qu'enchaîner « objets », « statistiques » et « exporter ».
- `automation/model_builder.py` construit le modèle livré et les modèles exportés d'une configuration.
- `ui/config_tab.py` : la liste des cartes et la barre « configuration chargée ».
- `core/help_texts.py` et `ui/help_panel.py` : l'aide par onglet. Chaque libellé en gras de l'aide doit exister à l'écran (`tests/test_help_texts.py`).
- Les exports passent par `ExportTask`, en tâche de fond.

## Pourquoi cette séparation

- **`core/` ne dépend jamais de Qt.** Toute règle métier (couverture, agrégation, KPI, groupes, période, cache) est donc testable avec `pytest` seul, sans QGIS installé — c'est ce qui a permis d'écrire les 92 tests unitaires du dépôt sans environnement QGIS.
- **`net/` isole le seul point de contact avec le réseau** derrière un protocole `Transport` (une méthode `request(path, params) -> TransportResponse`). Les tests utilisent un `FakeTransport` ; l'exécution réelle utilise `QgsTransport` (QgsNetworkAccessManager + gestionnaire d'authentification QGIS, proxys et paramètres réseau QGIS respectés).
- **`workers/` est la seule couche qui touche aux threads.** `QgsTask` exécute les algorithmes en tâche de fond et ne communique avec l'UI que par signaux Qt (`stepProgress`, `loaded`/`failed`, `finishedWithResults`) — jamais d'appel direct à un widget depuis le thread de travail.
- **`ui/` ne fait qu'assembler.** `main_dialog.py` ne recalcule rien lui-même : il lance les algorithmes (via les workers, et par une tâche pour les exports) et reflète le résultat dans les widgets.

## Flux de chargement du catalogue (section 3)

`MainDialog._load_from_api` → `CatalogLoadTask` → algorithme `objets` → `net.catalog_service.build_catalog()` (thread de travail) → progression émise à chaque étape (connexion, permissions consommateur, par datastore : offerings, détail des offerings, endpoints, permissions producteur) → `ProgressDialog` (UI) affiche l'étape courante, le datastore, les compteurs cumulés et le temps écoulé → `Catalog` renvoyé par le signal `loaded`, mis en cache (`core.cache_service`), puis reflété dans les deux sélecteurs.

Un échec sur un datastore est capturé (`DatastoreLoadError`), n'interrompt pas le chargement des autres, et alimente la feuille `Journal_erreurs` des exports.

Avant de lancer `CatalogLoadTask`, `_load_from_api` lance d'abord un `DatastoreListTask` (un seul appel `GET /users/me`, rapide) et affiche `DatastoreSelectionDialog` avec le résultat ; l'ensemble des identifiants cochés (persisté via `QgsSettings`, `settings_store.get/set_selected_datastore_ids`) est passé comme `datastore_filter` à `CatalogLoadTask`/`build_catalog()`, qui ignore alors les autres datastores. Les permissions consommateur ne sont pas concernées par ce filtre.

## Onglet Datastores

Indépendant du catalogue de statistiques : `DatastoreInfoTab` déclenche lui-même `DatastoreListTask` (bouton « Actualiser la liste des datastores ») puis, pour les seuls datastores cochés, `DatastoreInfoTask` → algorithme `entrepots` → `net.datastore_info_service.fetch_many_datastore_info()` (`GET /datastores/{id}`, 10-30s par appel, erreurs isolées par datastore comme pour le catalogue). Les deux tâches partagent le même garde-fou « une seule opération réseau à la fois » que le reste de la fenêtre (`MainDialog._start_task`/`_finish_task`).

## Flux de requête de statistiques

`MainDialog._run_query` construit la liste dédupliquée des objets sélectionnés (les groupes utilisateur sont développés en leurs offerings membres à cette étape), lance `StatsQueryTask` → algorithme `statistiques` → `net.stats_service.fetch_many()` (une erreur par objet n'interrompt pas le lot) → les `StatsResult` bruts (avec leurs points temporels non agrégés) sont conservés tels quels dans `MainDialog.results`.

## Dashboard et exports : une seule source de vérité

`core.export_context.build_export_context()` est appelé à la fois par l'algorithme `exporter` et (indirectement, via les mêmes fonctions `core.aggregation_service`/`core.dashboard_service`) par l'onglet Dashboard. Les deux ne peuvent donc pas diverger. La règle centrale — ne jamais mélanger deux niveaux d'analyse dans un même total — est appliquée une seule fois, dans `core.dashboard_service`, et respectée partout ailleurs.

`core.dashboard_service.time_evolution()` réduit une série à une seule courbe agrégée (utilisé pour l'évolution des offerings, unité atomique). `grouped_time_evolution()` en est la variante multi-courbes : elle conserve une liste de valeurs par `series_key` au lieu de tout sommer, pour les évolutions « par groupe » et « par datastore » où une courbe unique reproduirait simplement le total des offerings. Le rendu correspondant, `charts.chart_widgets.make_multi_line_chart()`, suit le même repli QtChart/QPainter que les autres graphiques et affiche une légende (contrairement à `make_line_chart()`, mono-courbe, dont la légende reste cachée). Le même triplet de graphiques (offerings/groupe/datastore, hits et volume) est câblé indépendamment dans `ui.dashboard_widget` (toujours visible, quel que soit le niveau sélectionné dans les filtres) et dans `exporters.xlsx_exporter._dashboard_sheet` (tables larges - une colonne par groupe/datastore - consommées par un `LineChart` openpyxl via `titles_from_data=True`, qui prend directement les noms de colonnes comme légende).

## Pourquoi les groupes ne sont pas de simples filtres

Un groupe est une liste d'`offering_id` choisie par l'utilisateur, indépendante de l'API. `core.aggregation_service.group_series()` reclasse les points bruts de chaque offering membre dans le grain d'analyse choisi **avant** de les sommer (jamais par égalité stricte de `period_start`, les offerings n'ayant aucune garantie de renvoyer des bornes identiques), et deux groupes qui partagent une offre restent calculés indépendamment (`core.group_service.overlapping_pairs` sert uniquement à avertir l'utilisateur).
