# Installation et connexion

## Installer

1. Téléchargez le fichier `geoplateforme_usage_stats_plugin_<version>.zip` depuis la [dernière version publiée](https://github.com/IGNF-Xavier/qgis_gpf_stats/releases/latest).
2. Dans QGIS : **Extensions → Installer/Gérer les extensions → Installer depuis un ZIP**.
3. Ouvrez le menu **Extensions → Statistiques analytiques Géoplateforme → Ouvrir…**.

## Se connecter

Le plus simple est d'utiliser la connexion de l'extension **Géoplateforme** de QGIS :

1. installez cette extension et connectez-vous avec elle : elle crée la configuration `geoplateforme_cfg` ;
2. dans le plugin de statistiques, cliquez sur **Connexion…** (en haut à droite) et choisissez `geoplateforme_cfg`.

Le plugin suit ensuite cette configuration par son nom, même si l'extension la recrée. Il ne stocke aucun mot de passe.

## Se repérer dans la fenêtre

![La fenêtre avec l'aide ouverte](images/aide.png)

Le panneau d'aide, à droite, suit l'onglet affiché. Le bouton **Aide** le replie ou le rouvre ; le plugin retient votre choix. **Glossaire…** et **Documentation** sont en bas du panneau.

Les chargements, les interrogations et les exports se font en arrière-plan : QGIS reste utilisable.
