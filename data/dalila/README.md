# data/dalila

Données de Dalila.

- `afi.sql` : export de la base d'AFI (phpMyAdmin, MariaDB 10.11, généré le 13 novembre 2026). Il est suivi
  par git parce que le dépôt est privé. Ne jamais le modifier : l'import (#25) le lit tel quel.
- Tout autre fichier de ce dossier est ignoré par git et se partage en dehors du dépôt, comme
  `data/rassed/raw` et `data/rassed/clean`.

Le fichier contient des données d'AFI (conversations de visiteurs, noms de promoteurs, contacts
d'administrations). Si le dépôt devient public, il faut le retirer du dépôt et de son historique avant.
