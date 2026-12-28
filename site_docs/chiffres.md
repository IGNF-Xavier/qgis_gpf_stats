# Comprendre les chiffres

## Requêtes et volume

Une requête est un appel à un service, pas un utilisateur. Le volume est la quantité de données renvoyée.

## Niveaux

- **Communauté** : tous les services diffusés par la communauté ; correspond à la somme de ses endpoints.
- **Endpoint** : un service technique (WFS, WMS, téléchargement…).
- **Offre** : une donnée publiée sur un service.
- **Permission** : un droit accordé sur des offres.

Ces niveaux se recouvrent et ne s'additionnent pas.

## Finesse et ancienneté

La plateforme choisit la finesse du détail selon l'ancienneté de la date de début :

- moins de 30 jours environ : une valeur toutes les 5 minutes ;
- au-delà : une valeur par jour, issue d'agrégats calculés après coup.

## Contrôle de fiabilité

Pour les journées récentes, le plugin compare les données de 5 minutes et les agrégats journaliers des offres. Chaque jour de la période a sa case, datée : ✓ quand les deux concordent, ✕ quand ils diffèrent de plus de 1 %, – quand la comparaison n'est pas possible (les deux derniers jours, pas encore cumulés ; une journée incomplète ; un jour de plus de 30 jours). Survolez une case pour voir les valeurs ou la raison. Sur une longue période, seuls les 31 derniers jours sont affichés.

Au-delà de 30 jours, ce contrôle n'est plus possible : préférez alors les totaux des communautés et des endpoints.

Les dates et les journées sont exprimées en temps universel.
