# proc_conversation

Module partagé des deux assistants de Rassed (briefing de la DG et assistant juridique) : il leur donne une mémoire
de conversation faite de **références seulement**. Il n'appelle jamais de modèle et ne stocke jamais de texte :
ni question, ni réponse, ni montant, ni estimation, ni nom, ni date.

Règle : les faits viennent du code. Chaque tour recalcule ses faits par les outils ; la mémoire ne sert qu'à savoir
de quel marché, lot, article ou délai la personne parle.

## L'état (schéma fermé)

`ConversationState` est figé, refuse tout champ en plus (`extra="forbid"`, `strict`), tous les champs sont facultatifs.
La valeur stockée est `state.model_dump_json()` et rien d'autre.

| Champ | Type | Sens |
| --- | --- | --- |
| `tender` | entier 1 à 9999 | dernier marché cité et utilisé |
| `lot` | entier 1 à 99 | son lot, seulement avec `tender` |
| `topic` | rubrique du briefing | dernière rubrique du briefing |
| `sections` | au plus 4 parmi `tender, article, procedure, search` | dernières sections juridiques |
| `evaluation_max_days` | entier 0 à 3650 | dernier délai utilisé |
| `article` | clé d'article (`ARTICLE_KEY_PATTERN`, 32 au plus) | dernier article |
| `nature` | `works, supplies, services, studies` | dernière nature |
| `category` | une des quatre catégories juridiques | seulement avec `nature` |
| `language` | `fr, ar, aeb` | langue de réponse demandée explicitement |

## Identifiants, clés, expiration

- `conversation_id` : `secrets.token_urlsafe(16)`, 22 caractères, généré par le serveur. Un identifiant inconnu,
  expiré, d'un autre compte ou de l'autre assistant n'est jamais repris : un identifiant neuf et un état vide.
- Clé : `afi:conversation:v1:{assistant}:{owner_id}:{conversation_id}` ; `owner_id` est l'identifiant du compte.
- Chaque tour se termine par une sauvegarde qui relance l'expiration (inactivité).
- `POST /assistant/conversations/reset` (corps `assistant`, `conversation_id`) oublie la conversation **du compte
  connecté** et répond toujours 204 sans corps : identifiant inconnu, expiré ou d'un autre compte, même réponse.
  Politique d'accès : rôles de lecture des marchés (`READ_TENDERS`).

## Classement des nombres

`read_cues(question)` lit la question sur une copie pliée (casse, accents, chiffres arabes orientaux, tatweel).
Un chiffre collé à des lettres est une lettre (`9asdi`, `3la`), sauf une unité exacte (`5000dt`, `20j`).
Chaque suite de chiffres est classée une seule fois, dans cet ordre : `amount` (monnaie ou mot de montant à côté,
suite groupée ou décimale, même après un mot « marché »), `article`, `tender`, `lot`, `days`, puis `bare`.
Seuls `tender`, `lot`, `days` et `article` sont des références. La valeur d'un montant ou d'un nombre nu ne sort
jamais de `read_cues` : seuls les booléens `has_amount` et `has_bare` sortent. `mentions` et `is_amount` répondent
par oui ou non sur une valeur.

## Règles de fusion (`resolve`)

- **R1** ce que la question nomme l'emporte sur l'état.
- **R2** une anaphore, une correction ou une suite, sans marché nommé, reprend le marché (et son lot) mémorisé ; de
  même pour l'article.
- **R3** une anaphore sans rien à lier demande le marché (`missing_tender`).
- **R4** une correction garde le reste et rejoue la rubrique ; une suite garde les références, pas la rubrique.
- **R5** sans indice, on repart de zéro, sauf la langue.
- **R6** la langue demandée reste.
- **R7** un nombre n'est une référence qu'avec son indice ; un nombre nu dans un tour à mémoire demande de préciser
  (`unclear_number`) ; un numéro d'article n'est jamais ambigu.
- **R8** deux marchés nommés ne sont jamais écrasés.
- **R9** un lot seul prend le marché mémorisé ; un marché sans lot efface le lot ; pas de catégorie sans nature.
- **R10** la fusion est validée en dernier ; si elle échoue, rien n'est écrit.
- **R11** un montant n'est jamais une référence, quel que soit l'analyseur qui l'a lu : le tour est traité comme
  avant, sans héritage, état inchangé.

## Réglages

`CONVERSATION_STORE` (`redis` par défaut, ou `memory`), `CONVERSATION_TTL_MINUTES` (30, de 1 à 1440),
`CONVERSATION_TIMEOUT_S` (0,2, au plus 2). L'URL Redis vient de `REDIS_URL`.

## Garanties

Références seulement (aucun texte, montant, nom ni date représentable) ; un montant ne devient jamais une référence ;
isolation par compte et par assistant ; identifiants générés par le serveur ; expiration à l'inactivité ; une panne
du magasin ne fait jamais échouer une question (le tour repart vide, les écritures sont ignorées) ; les journaux ne
contiennent que des issues, jamais une clé ni une valeur ; les faits sont recalculés à chaque tour.
