# dalila_conversation — conversation guidée de Dalila (issue #30)

Un visiteur cherche un terrain dans les zones industrielles de l'AFI. La conversation est guidée :
gouvernorat → zone → surface → trois lots classés → choix d'un lot (jusqu'à trois lots comparés). **Aucune
valeur n'est écrite par le modèle** : les cartes, les étiquettes, les textes et les boutons sont produits par le
code ; le modèle ne rédige qu'une phrase d'introduction, seulement à partir de trois candidats, et elle est
contrôlée avant l'envoi. Une conversation gardée se reprend sans appel de modèle.

## Ce que le module possède

| Élément | Rôle |
|---|---|
| `contract.py` | surface publique : `converse`, `resume`, `forget`, `health`, l'état typé `DialogueState` et la réponse `ConverseReply` |
| `flow.py` | table de transitions explicite (pure) : `governorate → [sector] → zone → area → ranked → done` (l'étape `sector` n'existe que si le catalogue liste des secteurs ; `flow.settle` ramène à `zone` un état resté à `sector` quand la liste est vide), plus `restart` et l'élargissement de zone depuis `ranked` |
| `parse.py` | `read_area` : un seul entier, espaces de milliers, repère facultatif ; jamais `str.isdigit` |
| `choices.py` | boutons construits par `dalila_tools.group_lots` : seuls les codes qui ont des lots |
| `tags.py` | étiquettes `ZONE`, `LOT`, `PDF`, `CHOIX`, toutes écrites par le code |
| `texts.py` | textes fixes fr/ar, questions et comptes remplis par `{n}` |
| `store.py`, `settings.py`, `memory.py` | état par `(device_id, conversation_id)`, expiration d'inactivité |
| `spec.py` | `AgentSpec` Dalila : une route, l'outil `rank_lots`, **les huit entrées en `context_params`** |
| `render.py` | copie champ par champ de `RankingResult` vers les cartes ; textes du code |
| `gate.py` | porte sur le texte **final** : fondement partagé (`modules.grounding`), valeur de lot dans la prose, compte, classement de l'agent comparé à celui du code |
| `service.py` | un tour : mémoire, langue, choix ou surface, transition, classement par le code, agent (≥ 3), réécriture, porte, étiquettes ; et la reprise d'une conversation gardée |

Aucun import d'un autre module hors de son `contract.py` (`lint-imports`, aussi dans pytest).

## Un tour, dans l'ordre

1. `memory.begin` : état connu, ou état neuf avec un **nouvel** identifiant de conversation.
2. Langue : `request.language` (la locale de l'écran) s'écrit dans l'état avant le tour et commande le texte ;
   sinon `language.detect(use_model=False)`. L'Arabizi est toujours converti avant l'analyse par
   `language.arabizi_to_arabic`, sans changer la langue quand l'écran en impose une.
3. Choix : la clé est résolue **parmi les boutons offerts pour l'étape courante** ; une clé inconnue, ou d'une
   autre étape, donne `restate` sans toucher l'état.
4. Surface : `parse.read_area` ; `"unclear"` donne `restate` sans toucher l'état. Aucun nombre saisi ne devient
   un paramètre d'outil : la surface va dans `state.requested_area`.
5. Transition : `flow.next_state` (après `flow.settle`, appliqué aussi à `resume`).
6. À l'étape `ranked`, le code appelle `rank_lots` **d'abord** : les cartes, le compte et l'issue viennent de
   cette sortie. Sous `RANKED_TOP` candidats, aucun appel de modèle : le texte est écrit par le code. À partir de
   trois, `agent.run` reçoit une question **écrite par le code** (le texte du visiteur n'est pas envoyé au
   modèle), le contexte porte les huit entrées de `RankingInput` dont `top=3`, et la porte compare
   `AgentReply.outputs["rank_lots"]` au classement du code : manquant ou différent donne `ranked_mismatch`, repli
   sur le texte du code, cartes du code.
7. Réécriture : pour un visiteur en écriture arabe, `language.rewrite_reply` sur l'introduction seulement.
8. Porte : `gate.gate_problems` sur le texte final (après réécriture). Tout problème force le texte du code et
   `model_written=false` ; les cartes restent celles du code.
9. Étiquettes, boutons, sauvegarde de l'état.

## Phrase libre aux étapes gouvernorat et zone

À ces deux étapes, une phrase tapée est lue par `match.read_slots` (code pur, aucun modèle, aucune similarité) puis
appliquée par `flow.fill` : gouvernorat, puis zone de ce gouvernorat, puis surface. Seul ce qui manque est demandé.

- Un nom ne correspond que par égalité de formes normales, sur n'importe quelle suite de mots consécutifs
  (chiffres Arabizi 3/7/9 dans un mot latin, article et proclitiques arabes). Un nom partiel ne correspond pas.
- Plusieurs boutons possibles : jamais de choix au hasard. Le texte `ambiguous` s'affiche avec exactement ces
  boutons (plus « Recommencer » à l'étape zone), l'issue reste `restate`, les autres réponses sont gardées.
- Surface dans la phrase : les mots de lieu sont retirés avant la lecture (un chiffre de zone n'est jamais une
  surface) ; une unité autre que m² (hectares, ares, km...) rend la surface incertaine ; un nombre sans unité
  n'est lu que s'il côtoie un lieu (« Kairwan 2026 » reste un échec, « 5000 » seul aussi) ; « 5000 m2 » seul est
  une surface en attente.
- Surface en attente : gardée dans `requested_area` à travers les boutons, effacée par « Recommencer ». Une
  surface incertaine efface toujours l'ancienne : on ne classe jamais sur une valeur périmée.
- `ConverseReply.requested_area` vient de l'état sauvegardé, posé au même endroit par `converse` et `resume`
  (aussi après une réinitialisation sur erreur).
- Une phrase qui ne nomme rien reste l'échec d'avant : terme en attente (capture d'apprentissage inchangée) puis
  `restate`. Une phrase qui trouve quelque chose efface le terme en attente. Les tours vocaux ne gardent aucun
  terme ; une transcription qui nomme un seul bouton reste ce bouton, une phrase entière dite est lue comme du
  texte (surface en attente) : la lecture complète de la voix relève de #297.
- Numéro de lot : le visiteur lit le numéro AFI (boutons, étiquettes `LOT`/`PDF`/`CHOIX`), jamais l'identifiant,
  sauf si le lot n'a pas de numéro. L'état garde `shown_lot_numbers`, parallèle à `shown_lot_ids`, pour l'étape
  `done` et la reprise.

`resume` relit l'état, applique la langue de l'écran, redessine l'étape courante **sans appel de modèle**
(`_advance`, `_done`, `_ranked_by_code` qui rafraîchit les lots affichés) puis sauvegarde (expiration glissante).
Un identifiant inconnu ou expiré donne un état neuf avec un nouvel identifiant.

## Règles et calculs introduits, et leur nature

Aucune de ces constantes n'est une règle légale. La nature suit `kernel.results`.

| Constante / calcul | Nature | Valeur | Test de bornes |
|---|---|---|---|
| `RANKED_TOP` | interne (équipe, `to_confirm` dans `dalila_tools/config/tools.yaml`) | 3 | égal à `ranking.default_top` ; candidats 0 / 2 / 3 / 4 |
| `MAX_CHOSEN_LOTS` | recommandation | 3 | 0→1 et 2→3 acceptés ; à 3, plus de bouton lot ; doublon et lot non affiché refusés |
| `MAX_REQUESTED_AREA`, surface ≥ 1 | recommandation | 10 000 000 | 0 refusé, 1 accepté, MAX accepté, MAX+1 refusé |
| Analyse de la surface, signe collé incertain | code | — | `test_parse_area.py` |
| Identifiant d'appareil | interne | 16 à 64 caractères | 15 / 16 / 64 / 65 |
| Longueur du texte | interne | 500 caractères | 500 / 501 |
| Inactivité (`DALILA_CONVERSATION_TTL_S`) | interne | 1800 s | à `ttl-ε` présent, à `ttl` absent |
| Issue selon le nombre de candidats | code | 0 → `none_found`, 1–2 → `fewer_than_three`, ≥ 3 → `ranked` | 0 / 2 / 3 / 4 |
| Ordre des ex æquo | de `dalila_tools.ranking` | `TIE_BREAK` | `test_tie_order_follows_tie_break` |

`MAX_REQUESTED_AREA` est un choix d'équipe : aucune source AFI ne fixe de borne haute. Il est marqué
`recommendation` et à confirmer.

## Ce que le modèle n'écrit jamais

- Aucun identifiant de lot, surface, score, rang, compte, prix ni date dans le texte visible. La prose ne peut
  citer que le nombre de candidats ; `gate.py` vérifie le texte **rendu**, donc aucune valeur ne peut se placer
  à côté du mauvais lot.
- Aucun paramètre d'outil : les huit entrées de `rank_lots` sont dans le contexte (`context_params`), et
  `spec.py` ne laisse donc aucun paramètre au modèle (le plafond `MAX_DECIDED_PARAMS` de `agent` ne s'applique
  jamais ici).
- Aucune étiquette ni unité : elles viennent de `tags.py` et des définitions d'outil. La règle des crochets de
  `agent` n'est pas assouplie.
- Le texte du visiteur n'est pas stocké : la mémoire ne garde que des codes et des références
  (`test_only_state_stored_no_text`).

L'agent appelle LunaRoute (`dalila.route`, `dalila.draft`), les données étant de niveau `internal`. Si aucun
modèle ne répond, la réponse du code part quand même, avec les trois cartes et `model_written=false`. Sous trois
candidats, le modèle n'est pas appelé du tout.

## Trous de données, assumés et signalés

- **Pas de nom de gouvernorat** dans le dump : le bouton affiche « Gouvernorat {id} » / « ولاية {id} ». Sujet de
  suivi (données).
- **Pas de nom de zone en arabe** dans `group_lots` : le nom enregistré (français) est affiché tel quel en arabe
  quand il existe, sinon « منطقة {code} ».
- **Unité de surface non documentée** (`tools.yaml`, `area_column`) : l'écran ne l'énonce pas et l'outil n'a pas
  d'`units` pour `area`. Aucune conversion d'hectare.
- **Pas de prix** : `rank_lots` n'en renvoie pas ; la réponse n'a aucun champ de prix.
- **Pas de question de secteur** : hors périmètre de #30 ; la table secteur → `nature_code` et la décision
  produit restent un sujet de suivi, même si la sémantique (#29) est close.
- **L'étiquette `PDF`** pointe sur la fiche du lot ; le fichier PDF n'est pas construit. L'écran l'affiche
  désactivée, avec « bientôt ».

## Événements insights

Chaque tour de `converse()` publie des événements sur le bus, **en codes uniquement** (`insight_events.py`). `resume()`
et `forget()` ne publient rien.

| Événement | Quand | Charge utile |
|---|---|---|
| `dalila_conversation.turn_completed` | chaque tour | `step`, `outcome`, `language` |
| `dalila_conversation.search_completed` | le tour qui **entre** dans `ranked` avec une issue `ranked`, `fewer_than_three` ou `none_found` | `governorate_id`, `zone_code`, `area_band`, `outcome`, `candidates` |
| `dalila_conversation.search_unmet` | idem, quand l'issue est `none_found` ou `fewer_than_three` | idem |

Toutes portent `session_ref`, `session_key_fp` et `actor_kind="user"`. La session est
`HMAC(SESSION_REF_KEY, "dalila:" + conversation_id)` (`identity.visitor_session_ref`) : stable pour une conversation,
non liable entre conversations, jamais l'identifiant lui-même.

- **Jamais publiés** : le texte tapé, la surface brute (seulement sa tranche `area_band`), `device_id`,
  `conversation_id`. Les tranches (1 000 / 5 000 / 20 000 / 100 000 m²) sont un choix d'équipe, étiquette
  `recommendation`.
- Choisir un lot au pas `ranked` n'est pas une nouvelle recherche. Une recherche dont l'introduction est refusée par la
  garde (`outcome="fallback"`) ou dont le classement est indisponible n'émet que `turn_completed`.
- `SESSION_REF_KEY` absent ou trop court : l'événement part sans référence (il sera retenu par la règle des 5 sessions)
  et un avertissement sans valeur est journalisé. Tout échec de publication est avalé : `converse()` ne lève jamais.
- La capture et la règle de confidentialité sont dans `insights` ; le tableau de bord lit les résumés nocturnes.

## Réglages

| Variable | Défaut | Rôle |
|---|---|---|
| `DALILA_CONVERSATION_STORE` | `redis` | `memory` en test |
| `DALILA_CONVERSATION_TTL_S` | `1800` | expiration d'inactivité |
| `DALILA_CONVERSATION_TIMEOUT_S` | `0.2` | délai Redis |

Aucune clé, aucune URL avec identifiant dans le dépôt : `REDIS_URL` vient de la configuration de la plateforme.

## Tests

```
cd platform && python -m pytest modules/dalila_conversation -q && lint-imports
cd platform && python -m pytest app/tests/test_api_dalila_conversation.py app/tests/test_access.py -q
```

Le test Redis (`tests/test_memory_redis.py`) porte le marqueur `redis`, comme son voisin `proc_conversation`.
