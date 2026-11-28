# proc_watch : veille réglementaire

La veille lit, une fois par jour, la liste des avis publiés sur un portail réglementaire et propose chaque
nouvel avis à une personne. Elle est **désactivée par défaut** (`WATCH_ENABLED=false`, `WATCH_LISTING_URL` vide).

## Ce que la veille fait

- Tous les jours à 6 h 30 (heure de Tunis), la tâche `proc_watch.daily_run` du worker lit au plus
  `WATCH_MAX_PAGES` pages de la liste (`<WATCH_LISTING_URL>?<WATCH_PAGE_PARAM>=<n>`).
- Chaque ligne valide devient un élément « en attente » (`pending`), identifié par son lien. Un élément déjà
  connu n'est jamais réécrit ; si le titre, la référence ou la date d'un élément connu change, le changement est
  noté dans son historique.
- Un seul passage à la fois : un second passage répond `busy` sans rien écrire.
- Les erreurs (page illisible, ligne refusée, délai dépassé) sont comptées dans le rapport par nom de classe, sans
  texte tiré de la page.

## Ce que la veille ne fait jamais

- Elle n'importe **jamais** dans le corpus juridique (`proc_legal`) : aucun import, aucune écriture.
- Elle ne modifie **jamais** une règle du catalogue (`proc_rules`).
- Elle ne confirme **rien** : aucun avis n'est appliqué de lui-même.
- Elle n'envoie rien et ne contacte personne.
- Les pages lues sont des données, jamais des instructions : rien de ce qu'elles contiennent ne change le
  comportement de la veille. Seuls les liens de l'hôte configuré sont retenus.
- Aucun modèle n'intervient : le résumé du jour (« digest ») est construit par le code.

## Balisage supposé, non confirmé

Le lecteur attend une page avec un tableau `table#avis` dont chaque ligne `tr.avis` contient des cellules
`td.ref` (référence), `td.date` (date au format JJ/MM/AAAA), `td.titre` (avec un lien `a`) et `td.resume`
(extrait). **Ce balisage est une hypothèse** : il n'a pas été confirmé sur le vrai portail, et les tests
utilisent uniquement des pages fictives (`tests/fixtures/fictif_portail_*.html`). Si la structure réelle est
différente, la page est refusée (`PageStructureUnknown`) et le rapport le dit ; il faut alors adapter
`portal.py`, pas contourner.

## Ce qu'une personne doit faire avant d'activer la veille

1. Lire les conditions d'utilisation du portail et vérifier qu'une lecture automatique quotidienne est permise.
2. Ouvrir la vraie page de liste et vérifier sa structure réelle par rapport au balisage supposé ci-dessus ;
   adapter `portal.py` et ses tests si besoin.
3. Renseigner `WATCH_LISTING_URL` (https, sans `?` ni `#`) puis `WATCH_ENABLED=true`, et lire le premier rapport
   et `/health/proc_watch`.

## Décision sur un élément

Seul le rôle `legal_admin` décide. Les rôles `director_general` et `procurement_officer` peuvent lire.

- `GET /watch/items` : le dernier digest et la liste des éléments (filtre `status`).
- `POST /watch/items/{item_id}/decision` : `accepted` ou `rejected`, avec une note facultative. Chaque décision
  est inscrite au journal d'audit (la note n'y figure pas). Une décision est définitive : une décision
  différente répond en conflit ; répéter la même décision est sans effet, sauf si l'inscription au journal avait
  échoué (la route répond alors 503) : renvoyer la même décision la répare.

**Accepter un avis le marque seulement « à suivre ».** Cela ne charge aucun texte : le chargement d'un texte dans
le corpus reste `rassed import-legal`, lancé par une personne, sur un fichier qu'elle a vérifié
(voir `modules/proc_legal/README.md`).

## Digest

Le digest du dernier passage terminé liste les éléments vus pour la première fois (titre, référence, date,
lien). Il est construit par le code, sans modèle, et exposé par `GET /watch/items`. Les résumés écrits par un
modèle font l'objet d'une demande de suivi séparée ; ils ne font pas partie de ce module.

## Ligne de santé

`GET /health/proc_watch` (public). Veille désactivée : `ok` avec `details.enabled = false`, sans toucher au
stockage. Veille activée : `details` donne le dernier passage, son statut, les pages lues, les éléments nouveaux
ou refusés, les échecs et le nombre d'éléments en attente ; l'état est `degraded` si aucun passage n'a eu lieu,
si le dernier a échoué, s'il date de plus de `WATCH_STALE_HOURS` ou s'il est resté bloqué en cours.

## Réglages

Voir le tableau des variables d'environnement du `README.md` racine (`WATCH_*`). `WATCH_STORE` : `db` (schéma
`proc_watch`) ou `memory` (tests).

## Tests

`pytest modules/proc_watch app/tests/test_watch_job.py app/tests/test_api_watch.py`. Aucun test ne contacte un
réseau : les pages viennent de fichiers fictifs et d'un serveur local sur 127.0.0.1.
