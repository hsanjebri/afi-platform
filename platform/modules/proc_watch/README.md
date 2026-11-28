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
- Elle ne remplace **jamais** un champ lu sur le portail : titre, référence, date et lien restent tels quels ; un résumé s'affiche à côté, jamais à la place.
- Le résumé du jour (« digest ») est construit par le code ; seul le résumé facultatif d'un avis (voir ci-dessous) est écrit par un modèle.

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
lien). Il est construit par le code et exposé par `GET /watch/items`.

## Résumé facultatif d'un avis

Pour chaque nouvel avis, la veille peut demander à un modèle un résumé de une ou deux phrases. C'est un texte
**généré**, étiqueté « Résumé rédigé par un modèle, à valider » (et son équivalent arabe) ; il ne change ni le
statut d'un avis, ni ses champs lus, ni le journal d'audit, et il survit à une décision.

- **Quand il est gardé.** Après la lecture des pages (jamais avant, donc jamais au détriment d'une page), pour les
  seuls avis créés pendant ce passage, dans le délai du passage. Le texte est gardé tel quel (1 à 600 caractères)
  seulement si le contrôle partagé du module `grounding` (`source_problems`) ne trouve ni quantité, ni date, ni mois,
  ni jour, ni numéro d'article, ni lien, ni nombre écrit en toutes lettres qui ne figure pas à l'identique dans le
  titre, la référence, la date ou l'extrait de l'avis. Sinon il est refusé et jeté, jamais corrigé ni tronqué.
- **Sans modèle, sans erreur.** Si aucun modèle local n'est disponible, ou s'il échoue ou dépasse le délai, l'avis
  n'a pas de résumé ; le statut du passage ne change pas.
- **Où et comment.** Tâche `proc.watch_summary` du module `inference`, modèle local uniquement (`ollama.chat`, sans
  repli, une seule tentative). Le texte de l'avis est expurgé des données personnelles, puis encadré comme donnée
  non fiable ; il est étiqueté public.
- **Réglages.** `WATCH_MAX_SUMMARIES` : nombre maximal d'appels par passage (0 à 200, défaut 20 ; 0 = aucun
  résumé) ; `WATCH_SUMMARY_SECONDS` : attente maximale par appel (1 à 60, défaut 20).
- **Compteurs du rapport de passage.** `summaries_kept` (gardés), `summaries_refused` (refusés par le contrôle),
  `summaries_unavailable` (modèle absent, en échec ou trop lent), `summaries_skipped` (non tentés : limite atteinte,
  délai écoulé, ou appel précédent trop lent). Leur somme est égale à `items_new`. Aucun n'est un échec du passage.

## Ligne de santé

`GET /health/proc_watch` (public). Veille désactivée : `ok` avec `details.enabled = false`, sans toucher au
stockage. Veille activée : `details` donne le dernier passage, son statut, les pages lues, les éléments nouveaux
ou refusés, les échecs et le nombre d'éléments en attente ; l'état est `degraded` si aucun passage n'a eu lieu,
si le dernier a échoué, s'il date de plus de `WATCH_STALE_HOURS` ou s'il est resté bloqué en cours.

## Réglages

Voir le tableau des variables d'environnement du `README.md` racine (`WATCH_*`). `WATCH_STORE` : `db` (schéma
`proc_watch`) ou `memory` (tests).

## Tests

`pytest modules/proc_watch app/tests/test_watch_job.py app/tests/test_api_watch.py
app/tests/test_watch_summaries_end_to_end.py`. Aucun test ne contacte un
réseau : les pages viennent de fichiers fictifs et d'un serveur local sur 127.0.0.1.
