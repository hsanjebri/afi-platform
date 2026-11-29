# dalila_learning

Synonymes appris par Dalila : un mot tapé que la conversation n'a pas compris, puis résolu par un clic sur un
bouton, devient un synonyme de ce bouton. Collecte anonyme, vérification automatique en code, publication la nuit,
audit de chaque décision, annulation immédiate. Aucun modèle n'écrit ni ne choisit un synonyme.

Schéma PostgreSQL `dalila_learning` : `evidence`, `synonyms`, `decisions` (boîte d'envoi de l'audit), `runs`,
`night_lock`.

## Ce qui s'apprend

- Seulement des synonymes de concepts existants : un gouvernorat (`governorate:<code>`) ou une zone
  (`zone:<code>`). Jamais un lot, `zone:any` ni `flow:restart`.
- Seulement des mots **tapés** : un tour vocal ne crée ni terme en attente ni preuve.
- Le contenu des étiquettes passe avant : un mot égal à l'étiquette d'un bouton offert est compris sans apprentissage.

## Comment la boucle fonctionne

1. Au pas gouvernorat ou zone, un texte tapé qui ne correspond à aucun bouton (ni étiquette, ni synonyme publié)
   est gardé dans l'état de dialogue (`pending_term`) s'il passe `capture_term`, sinon rien n'est gardé.
2. Si le tour suivant est un clic sur un concept apprenable au même pas, la conversation appelle `record_evidence`
   (terme normalisé, concept, `conversation_ref`). Toute autre transition efface le terme en attente.
3. `conversation_ref` est le SHA-256 (32 premiers caractères hexadécimaux) de l'identifiant de conversation :
   l'identifiant lui-même n'est jamais stocké. Une preuve est unique par (terme, conversation).
4. Chaque nuit à 03:15 (Africa/Tunis), `run_night` agrège les preuves, vérifie, **prépare** (`staged`),
   **évalue**, puis **publie** si l'évaluation ne régresse pas. Les synonymes `staged` ne sont jamais visibles
   d'un visiteur.
5. Dès la publication, `published_synonyms()` les sert à la conversation : le tour suivant comprend le mot.

## Seuils et plafonds

Réglables par `DALILA_LEARNING_*`, mais **seulement plus stricts** (planchers et plafonds validés) :

| Réglage | Défaut | Borne |
|---|---|---|
| `min_conversations` | 5 | 5 à 100 |
| `min_dates` (dates de Tunis distinctes) | 2 | 2 à 30 |
| `min_consistency` (part du concept dominant) | 0,8 | 0,8 à 1,0 |
| `max_publications` (par date de Tunis, cumulé) | 10 | 1 à 10 |
| `retention_days` (preuves) | 30 | 2 à 90 |
| `night_hour`, `night_minute` | 3, 15 | 0-23, 0-59 |
| `stale_run_minutes` (reprise d'un verrou mort) | 60 | 5 à 720 |
| `store` | `db` | `db` ou `memory` |

La part se calcule sur toutes les conversations qui ont tapé le terme, tous concepts confondus. Une égalité entre
deux concepts n'est pas une preuve suffisante.

## Contrôles

Texte du visiteur : jeu de caractères strict (lettres latines ou arabes, espace, apostrophe, tiret, chiffres
arabizi `2 3 5 7 8 9` dans un mot d'au moins deux lettres), puis scan sortant complet de `guards` sur le texte
brut et sur le texte normalisé, puis bornes (2 à 40 caractères, 4 mots, une seule écriture, au plus 3 chiffres).

La nuit, premier échec gagnant, motif enregistré en `rejected` : `bounds`, `guards_finding`, `guards_refused`,
`already_a_label`, `label_collision`, `synonym_collision`, `ontology_collision`, `probe_regressed` (la sonde du
matcher : chaque étiquette et chaque synonyme doit encore se résoudre vers son propre concept, aucun terme vers deux
concepts). Les pannes passagères (`ontology_unavailable`, `labels_unavailable`) reportent le candidat sans
enregistrement. Au-delà du plafond de la date, les candidats sont reportés.

Évaluation : l'évaluateur est un argument obligatoire. Score avant (vue publiée) et après (vue publiée + préparée) ;
publication si `après >= avant`. Évaluateur indisponible (`None`) : la nuit est reportée (`deferred`), rien n'est
publié. Une nuit sans rien à préparer se termine sans appeler l'évaluateur : rien n'est jamais publié sans
évaluation.

Une seule exécution à la fois (verrou global avec jeton croissant ; toute écriture vérifie le jeton) ; un second
passage la même nuit renvoie `already_ran`. Chaque appel commence par rejouer l'audit en attente, puis purge les
preuves expirées.

## Annulation

`undo(id, by=...)` retire le synonyme publié sur-le-champ (effet au tour suivant) et **bloque le terme pour tous
les concepts** : il n'est plus jamais préparé ni republié, et les nouvelles preuves sont ignorées. L'annulation est
auditée (`dalila_learning.synonym.withdrawn`, acteur = `by`). Si l'écriture d'audit échoue, la décision reste en
boîte d'envoi et le prochain appel la rejoue.

## Audit

Publication, rejet, retrait et passage de nuit produisent un événement `audit` (clé de déduplication stable), écrit
dans la même transaction que le changement d'état, avec `audited = false` jusqu'à l'écriture. Un terme rejeté n'est
pas recopié dans l'audit ; aucune référence de conversation n'y figure.

## Lignes de commande

```
python -m modules.dalila_learning list [--status staged|published|rejected|withdrawn] [--limit N]
python -m modules.dalila_learning undo <id> --by <qui>
python -m app.dalila_learning_night run
```

Codes de sortie : 0 succès, 1 échec, 2 usage ou refus. Le module n'a pas de commande de nuit (l'évaluateur vit
dans `app`) ; le point d'entrée de nuit est `python -m app.dalila_learning_night run`, le même que celui de la
tâche Celery.

## Risques résiduels

- **Visiteur déterminé sur plusieurs jours** : quelqu'un qui tape un mot puis clique, depuis au moins cinq
  conversations sur au moins deux dates, peut faire publier un synonyme voulu.
- **Prénom seul** : un prénom nu (sans titre ni majuscules, ou après normalisation) échappe aux détecteurs de
  `guards` et peut passer comme terme.

Les deux sont bornés par les seuils (5 conversations, 2 dates, 80 % de part), le plafond nocturne de 10, l'audit
de chaque publication et l'annulation immédiate qui bloque le terme.

## Limite connue : jeux d'évaluation #18

Les jeux d'évaluation Dalila de #18 (`eval/dalila/...`) ne sont notés aujourd'hui que par l'adaptateur d'auto-test :
ils n'exercent pas la conversation et ne peuvent donc pas encore échouer. Le contrôle qui peut échouer
aujourd'hui est la sonde du matcher (`probe_regressed`). Tant qu'un adaptateur produit n'existe pas, l'évaluation
de nuit ne protège pas davantage.
