# Dalila : agent de conversation guidée

- **Issue :** #30
- **Statut :** à valider (plan de construction)
- **Nature / produit :** fonctionnalité · dalila
- **Modules touchés :** nouveau `platform/modules/dalila_conversation` ; déplacement de `grounding`,
  `numerals` et `lexicon` de `proc_assistant` vers `agent` ; ajouts à `platform/pyproject.toml`,
  `platform/modules/inference/registry.yaml`, `platform/app/api.py`, `platform/app/access.py`,
  `platform/app/tests/`, `web/`
- **Plan item :** D1-06, D1-07 · phase 1 · wave 2
- **Base :** `3be622e`, branche `issue-30-dalila-guided-conversation-agent`
- **Date :** 2026-11-28

## Contexte

Dalila accompagne un visiteur qui cherche un terrain dans les zones industrielles. La conversation est guidée :
gouvernorat, zone, surface, puis trois lots classés. Les faits (identifiants de lot, surfaces, scores, rangs)
viennent des outils de `dalila_tools` ; le modèle n'écrit que la phrase d'introduction. Le squelette `agent`
(#12) garantit déjà que les chiffres, signes et identifiants d'une valeur d'outil ne changent pas dans la
réponse ; il ne détecte pas un nombre écrit en lettres, un mot d'unité posé après une valeur, ni un mot unique
entre deux valeurs. Le présent lot ajoute le contrôle de fondement partagé et la porte avant envoi.

## Décisions

| # | Décision | Pourquoi | Alternative écartée |
|---|---|---|---|
| D1 | Nouveau module `platform/modules/dalila_conversation/`. | `agent` ne garde aucune mémoire par construction ; `proc_conversation` n'accepte que les types Rassed (`briefing`, `legal`, un `owner_id`, les champs d'un appel d'offres). | Élargir `proc_conversation` : transformerait un module Rassed en module partagé. |
| D2 | Les choix de bouton voyagent dans le contexte d'outil, jamais comme nombres liés. Les huit entrées de `rank_lots` sont des `context_params` : le modèle ne décide aucun paramètre. | Supprime le défaut A (un nombre saisi remplissait les huit entrées) et le plafond `MAX_DECIDED_PARAMS`. | Corriger `agent/tools.py` pour tous les produits : autre changement, à ouvrir en suivi. |
| D3 | Les nombres saisis sont lus par le code : `parse.read_area` accepte un entier, éventuellement suivi de `m2`, `m²`, `متر مربع` ou `mètres carrés`, et l'écrit dans `state.requested_area`. Toute autre forme reçoit une question écrite par le code. | Les faits viennent du code. | Laisser le modèle remplir la surface : c'est le défaut A. |
| D4 | Les trois lots classés sont rendus par le code (`ranked`, liste structurée), jamais par le modèle. La réponse est une introduction courte (modèle) plus les cartes (code) ; la prose ne peut citer que le nombre de candidats. | Supprime le défaut B par construction : aucune valeur de lot n'est écrite par le modèle. | Un vérificateur « la valeur est à côté de son lot » sur du texte libre : fragile en français, en arabe et en tunisien. Gardé seulement comme garde-fou (tout fait de lot dans la prose force la réponse du code). |
| D5 | Le contrôle de fondement devient partagé : `grounding.py`, `numerals.py` et `lexicon.py` passent dans `agent`, exportés par `agent/contract.py`. | Une seule porte de sûreté pour les deux produits ; `agent` possède déjà `Fact` et `WHITESPACE_OK`. | Deux copies d'un contrôle de sûreté. |
| D6 | La porte s'exécute sur le texte **final**, après `language.rewrite_reply`. | La réécriture arabe et tunisienne vient après l'agent ; le texte réellement envoyé doit être contrôlé. | Contrôler le texte de l'agent : le texte envoyé ne serait jamais vérifié. |
| D7 | Mémoire par `(device_id, conversation_id)` dans un petit magasin propre (mémoire pour les tests, Redis en production), avec expiration d'inactivité. Elle ne garde que `DialogueState` : aucun texte libre, aucun mot du visiteur. | Confidentialité : un texte saisi peut contenir un nom ou un téléphone. | Réutiliser `proc_conversation` (voir D1). |
| D8 | Le « parcours en huit étapes » est le graphe existant de #12. Aucun nouveau graphe. Le parcours guidé au-dessus a cinq étapes : `governorate → zone → area → ranked → done`. | Construire un second graphe dupliquerait #12. | — |
| D9 | Pas de question de secteur dans ce lot. | La correspondance secteur → `nature_code` exige #29, encore ouvert. | Inventer une table de correspondance. |
| D10 | Pas de prix dans ce lot. | `rank_lots` n'en renvoie pas ; les prix ne vivent que dans `zone_sheet`. Le « aucun prix ne diffère » du done-when est donc vrai et testé (le modèle de réponse n'a aucun champ de prix). | Ajouter `zone_sheet` au parcours : sujet de suivi. |
| D11 | L'étiquette `PDF` est produite par le code avec `ref=lot_id` et pointe vers la fiche du lot. Le fichier PDF lui-même est hors périmètre. L'écran affiche l'étiquette désactivée avec « bientôt ». | Aucun constructeur de PDF pour Dalila. | — |

**Dépendances.** #9 (langue) et #29 (sémantique) sont ouverts. Ce lot n'utilise que `detect`,
`arabizi_to_arabic` et `rewrite_reply`, déjà présents dans `language/contract.py`, et n'utilise pas #29 (D9).
#111 est clos : un rouge sur `language/tests/test_inference_wiring.py` doit être instruit, pas relancé.

## U0 — Fichier de plan et suivi

Aucun code. Ce fichier.

## U1 — `agent` : le contrôle de fondement passe par le contrat

- `git mv` de `proc_assistant/{grounding,numerals,lexicon}.py` vers `agent/`, imports internes corrigés.
- `agent/contract.py` : export `grounding_problems`, plus `__all__`.
- `proc_assistant/service.py` : appel par `agent.contract`.
- Tests déplacés : `test_grounding.py`, `test_numerals.py`, `test_grounding_allow.py`, `number_forms.py`.
  Un test `proc_assistant` prouve que son service refuse encore un nombre écrit en lettres (câblage).

**Validation :** `cd platform && python -m pytest modules/agent modules/proc_assistant -x -q && lint-imports`.

## U2 — `dalila_conversation` : contrat, état, analyse (pur, sans entrées-sorties)

- `contract.py` : `Step`, `TagKind`, `Outcome`, `DialogueState`, `ChoiceOption`, `Tag`, `RankedLotView`,
  `ConverseRequest`, `ConverseReply`, `converse`, `forget`, `health`.
- `flow.py` : `next_state` (table de transitions explicite ; `restart` efface l'état sauf la langue).
- `parse.py` : `read_area` (chiffres ASCII, arabo-indiens et étendus, espaces de milliers, repère facultatif ;
  `"unclear"` pour deux nombres, un décimal, un hectare, zéro ou plus de `MAX_REQUESTED_AREA` ; jamais `isdigit`).
- `choices.py` : boutons construits par `group_lots`, seulement les clés qui ont des lots.
- `tags.py` : `ZONE`, `LOT`, `PDF`, `CHOIX`, tous écrits par le code.
- `texts.py` : questions et réponses écrites par le code, en français et en arabe.
- `README.md` en français : constantes et leur nature (`recommendation` / `internal`), trou de données sur les
  noms de gouvernorat, unité de surface non documentée.
- Enregistrement de `modules.dalila_conversation` dans la liste d'indépendance de `platform/pyproject.toml`.

**Validation :** `cd platform && python -m pytest modules/dalila_conversation -x -q && lint-imports`.

## U3 — mémoire par appareil

- `store.py` (mémoire avec horloge injectée, Redis), `settings.py` (`DALILA_CONVERSATION_TTL_S`, défaut 1800,
  URL Redis de la configuration existante), `memory.py` (`begin`, `save`, `forget`).
- Entrée inconnue, expirée, illisible ou panne du magasin : état neuf avec un **nouvel** identifiant ; une panne
  est journalisée par classe et absorbée.

**Validation :** `python -m pytest modules/dalila_conversation/tests/test_memory.py -x -q`, puis le test Redis
avec `docker compose up -d redis`.

## U4 — câblage de l'agent et porte avant envoi

- `spec.py` : une route, un outil `rank_lots`, huit `context_params`, aucun paramètre décidé, `top=3` fourni par
  le code, `view_names`/`hidden_fields` pour que la vue du modèle ne porte que le nombre de candidats alors que
  les faits gardent tout ; tâches `dalila.route` et `dalila.draft` (ajout au registre d'inférence).
- `render.py` : copie champ par champ de `RankingResult` vers `RankedLotView` ; textes du code.
- `gate.py` : contrôle de fondement, fait de lot dans la prose, nombre incohérent, cartes incohérentes. Tout
  problème donne `fallback`, texte du code et `model_written=False` ; les cartes restent celles du code.
- `service.py` : mémoire, langue, résolution du bouton, analyse de la surface, transition, appel de l'agent,
  réécriture, porte, étiquettes, sauvegarde.
- Extension minimale d'`agent` : `AgentReply.outputs` (sortie brute de l'outil, hors `repr` et hors sérialisation)
  pour ne jamais appeler `rank_lots` deux fois.

**Validation :** `python -m pytest modules/dalila_conversation modules/agent modules/inference -x -q && lint-imports`.

## U5 — `app` : route, règle d'accès, santé

`POST /dalila/conversation`, `DELETE /dalila/conversation/{conversation_id}` (en-tête `X-Device-Id`), règle
`PUBLIC` (visiteur non connecté), module ajouté à `MODULES` et à `_HEALTH_MODULES`. La route ne fait que
traduire HTTP ; 422 sur un modèle invalide, jamais 500 pour un échec de l'agent.

**Validation :** `python -m pytest app/tests/test_api_dalila_conversation.py app/tests/test_access.py -x -q && lint-imports`.

## U6 — `web` : l'écran de conversation

`web/app/[locale]/(dalila)/dalila/page.tsx` remplace le texte d'attente (même `data-testid`), composants sous
`web/components/dalila/`, aides pures dans `web/lib/dalila-conversation.ts`, textes dans `fr.json` et `ar.json`,
tests dans `web/tests/`. Les cartes viennent de `ranked`, jamais du texte. Étiquette PDF désactivée, mention
« bientôt ». Aucun prix. RTL par la mise en page existante.

**Validation :** `cd web && npm test -- dalila && npm test -- i18n && npx tsc --noEmit`.

## Ordre d'atterrissage

`U0 → U1 → U2 → U3 → U4 → U5 → U6`. L'enregistrement `pyproject.toml` part avec U2 pour que `lint-imports`
garde le module dès son premier commit.

## Règles et calculs introduits, et leurs tests de bornes

| Règle / calcul | Nature | Test de bornes |
|---|---|---|
| `RANKED_TOP = 3` (= `default_top`) | interne (équipe, `to_confirm`) | égalité avec la configuration ; candidats 0/2/3/4 |
| `MAX_CHOSEN_LOTS = 3` | recommandation | 0 et 3 acceptés, 4 refusé |
| Surface : `1 ≤ area ≤ MAX_REQUESTED_AREA` | recommandation | 0 refusé, 1 accepté, MAX accepté, MAX+1 refusé |
| Analyse de la surface (chiffres, séparateurs, repère, pas de conversion d'hectare) | code | `test_parse_area.py` |
| Identifiant d'appareil de 16 à 64 caractères | interne | 15 / 16 / 64 / 65 |
| Texte ≤ 500 caractères | interne | 500 / 501 |
| Inactivité (1800 s par défaut) | interne | à `ttl-ε` présent, à `ttl` absent |
| Issue selon le nombre de candidats (0 / 1–2 / 3) | code | candidats 0, 2, 3, 4 |
| Ordre des ex æquo | de `dalila_tools` | `test_tie_order_follows_tie_break` |

Aucune de ces constantes n'est une règle légale ; chacune porte sa nature dans le README du module.

## Ce que les règles d'or interdisent ici

1. Le modèle ne produit jamais un identifiant de lot, une surface, un score, un rang, un compte, un prix ni une
   date dans la réponse visible : tout vient de `rank_lots`, copié par le code (D4).
2. Le modèle ne choisit aucun paramètre d'outil : les huit entrées sont dans le contexte (D2) et les nombres
   saisis sont lus par `parse.py` (D3).
3. Le modèle n'écrit ni étiquette ni unité. Les étiquettes viennent de `tags.py`.
4. Le texte brut du visiteur n'est pas envoyé au modèle à l'étape de classement, et aucun texte n'est stocké (D7).
5. Aucune réservation, soumission, notification ni contact d'AFI : `CHOIX` ne consigne qu'une préférence.
6. Les pages et documents sont des données ; les noms de zone importés ne deviennent jamais des instructions.
7. Aucune clé ni URL avec un identifiant dans le dépôt ; TTL et Redis viennent de `.env`.
8. `data/rassed/raw/` et le dump Dalila ne sont pas touchés.
9. Aucun test sauté (`AFI_TESTS_FORBID_SKIPS=1`) ; le test Redis est marqué `redis` comme son voisin.

## Ce qui pourrait casser en silence

- **`proc_assistant` après U1** : un import resté sur `proc_assistant.grounding` n'est vu que par
  `lint-imports` après le déplacement ; lancer toute la suite `proc_assistant`.
- **Découpage du lexique** : un mot Rassed déplacé dans `agent` ferait refuser du texte Dalila, ou l'inverse.
  `test_grounding.py` doit passer sans modification.
- **Module non enregistré** ou **route sans règle d'accès** : la garde refuse tout visiteur par défaut.
- **Porte sur le mauvais texte** : si `rewrite_reply` vient après la porte, les réponses arabes ne sont jamais
  contrôlées ; `test_gate_runs_on_rewritten_text` le garde.
- **Second appel à `rank_lots`** : les cartes et la vue du modèle pourraient diverger si les données changent
  entre les deux appels.
- **Plafond de faits** : la vue de classement fait environ 113 faits pour `MAX_FACTS=200` ; sortir `top` du code
  casserait la marge.
- **Boutons désynchronisés** : une clé `zone:<code>` d'un vieil onglet doit donner `restate`, jamais un
  remplissage aveugle.
- **Route publique qui appelle un modèle** : sans limitation de débit, sujet de suivi, non bloquant pour #30.
- **Unité de surface non documentée** : ajouter `units={"area": "m²"}` énoncerait un fait qu'AFI n'a pas confirmé.

## Sujets de suivi (hors #30)

1. `agent` : un nombre saisi lie toutes les entrées liables (`agent/tools.py`).
2. Dalila : PDF de la fiche de lot derrière l'étiquette `PDF`.
3. Dalila : question de secteur quand #29 fournira la correspondance.
4. Dalila : prix des zones dans la conversation.
5. Dalila : limitation de débit sur la route publique.
6. Données : noms de gouvernorat (aucune colonne aujourd'hui).

## Plan de recette (avant staging)

- **Chemin heureux :** `/fr/dalila` → gouvernorat → zone → « 5000 m2 » → 3 cartes ; identifiants, surfaces et
  scores comparés à un appel direct de `rank_lots` ; aucun prix ; PDF désactivé.
- **Même parcours en `/ar/dalila` :** RTL, libellés arabes, `٥٠٠٠` donne les mêmes lots.
- **Arabizi :** « n7eb 5000 m2 » lit la surface, répond en écriture arabe.
- **Données minces :** zone à 2 lots → 2 cartes et le compte honnête ; zone à 0 lot → texte « aucun lot » plus
  les boutons d'élargissement.
- **Saisie invalide :** « 5,5 ha », « 5000 ou 6000 » → question de reformulation ; 501 caractères → 422.
- **Mémoire :** rechargement de la page → la conversation continue ; autre profil → rien ; au-delà du TTL →
  nouveau départ ; « Recommencer » efface.
- **Modèle indisponible :** réponse du code avec les 3 cartes et `model_written=false`, jamais 500.
- **Fondement :** modèle factice renvoyant « Le lot 1001 offre 4002 » → repli, trace `lot_value_in_prose`.
