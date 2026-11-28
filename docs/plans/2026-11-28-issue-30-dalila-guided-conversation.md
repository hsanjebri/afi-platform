# Dalila : agent de conversation guidée

- **Issue :** #30
- **Statut :** construit, à valider (plan corrigé après revue)
- **Nature / produit :** fonctionnalité · dalila
- **Modules touchés :** nouveau `platform/modules/dalila_conversation` ; `modules/grounding` (lecture seule) ;
  ajouts à `platform/pyproject.toml`, `platform/modules/inference/registry.yaml`, `platform/app/api.py`,
  `platform/app/access.py`, `platform/app/tests/`, `web/`
- **Plan item :** D1-06, D1-07 · phase 1 · wave 2
- **Base :** `0e81573` (`origin/main`), branche `issue-30-dalila-guided-conversation-agent`
- **Date :** 2026-11-28, révision 2 (remplace la version du commit `1f4c5c5`)

## Contexte

Dalila accompagne un visiteur qui cherche un terrain dans les zones industrielles. La conversation est guidée :
gouvernorat, zone, surface, puis trois lots classés. Les faits (identifiants de lot, surfaces, scores, rangs)
viennent des outils de `dalila_tools` ; le modèle n'écrit qu'une phrase d'introduction, et seulement quand le
classement compte trois candidats ou plus. Les dépendances #9 (langue), #12 (squelette d'agent), #26 (outils
Dalila) et #29 (sémantique) sont closes ; #111 (tests de câblage de la langue, intermittents) est close aussi.

Le squelette `agent` (#12) garantit que les chiffres, signes et identifiants d'une valeur d'outil ne changent pas
dans la réponse. Il ne détecte pas un nombre écrit en lettres, un mot d'unité posé après une valeur, ni un mot
unique entre deux valeurs. Le module partagé `grounding` (#147) porte ces contrôles pour les deux produits.

## Décisions

| # | Décision | Pourquoi | Alternative écartée |
|---|---|---|---|
| D1 | Nouveau module `platform/modules/dalila_conversation/`. | `agent` ne garde aucune mémoire par construction ; `proc_conversation` n'accepte que les types Rassed (`briefing`, `legal`, un `owner_id`, les champs d'un appel d'offres). | Élargir `proc_conversation` : transformerait un module Rassed en module partagé. |
| D2 | Les choix de bouton voyagent dans le contexte d'outil, jamais comme nombres liés. Les huit entrées de `rank_lots` sont des `context_params` : le modèle ne décide aucun paramètre. | Supprime le défaut A (un nombre saisi remplissait les huit entrées) et le plafond `MAX_DECIDED_PARAMS`. | Corriger `agent/tools.py` pour tous les produits : autre changement, à ouvrir en suivi. |
| D3 | Les nombres saisis sont lus par le code : `parse.read_area` accepte un entier, éventuellement suivi de `m2`, `m²`, `متر مربع` ou `mètres carrés`, et l'écrit dans `state.requested_area`. Un signe collé au nombre (`-5000`, `+5000`, `−5000`) rend la surface incertaine. Toute autre forme reçoit une question écrite par le code. | Les faits viennent du code ; aucune surface n'est signée, donc un signe annonce autre chose. | Laisser le modèle remplir la surface : c'est le défaut A. |
| D4 | Les trois lots classés sont rendus par le code (`ranked`, liste structurée), jamais par le modèle. La réponse est une introduction courte (modèle) plus les cartes (code) ; la prose ne peut citer que le nombre de candidats. | Supprime le défaut B par construction : aucune valeur de lot n'est écrite par le modèle. | Un vérificateur « la valeur est à côté de son lot » sur du texte libre : fragile en français, en arabe et en tunisien. Gardé seulement comme garde-fou (tout fait de lot dans la prose force la réponse du code). |
| D5 | Le contrôle de fondement vient de `modules/grounding` (#147), atteint par `modules.grounding.contract.grounding_problems`. La branche ne déplace aucun fichier de `grounding`, `numerals` ni `lexicon`. | Une seule copie d'un contrôle de sûreté, déjà fusionnée et revue ; `proc_assistant` la partage. | Déplacer le contrôle dans `agent` : renommage en conflit avec `main`, deux copies à maintenir. |
| D6 | La porte s'exécute sur le texte **final**, après `language.rewrite_reply`. | La réécriture arabe et tunisienne vient après l'agent ; le texte réellement envoyé doit être contrôlé. | Contrôler le texte de l'agent : le texte envoyé ne serait jamais vérifié. |
| D7 | Mémoire par `(device_id, conversation_id)` dans un petit magasin propre (mémoire pour les tests, Redis en production), avec expiration d'inactivité. Elle ne garde que `DialogueState` : aucun texte libre, aucun mot du visiteur. | Confidentialité : un texte saisi peut contenir un nom ou un téléphone. | Réutiliser `proc_conversation` (voir D1). |
| D8 | Le « parcours en huit étapes » est le graphe existant de #12. Aucun nouveau graphe. Le parcours guidé au-dessus a cinq étapes : `governorate → zone → area → ranked → done`. | Construire un second graphe dupliquerait #12. | — |
| D9 | Pas de question de secteur dans ce lot. | Hors périmètre de #30 : la correspondance secteur → `nature_code` demande une décision produit et une table qui n'existent pas encore, même si #29 fournit désormais la sémantique. Sujet de suivi explicite, plus une dépendance à #29. | Inventer une table de correspondance dans ce lot. |
| D10 | Pas de prix dans ce lot. | `rank_lots` n'en renvoie pas ; les prix ne vivent que dans `zone_sheet`. Le « aucun prix ne diffère » du done-when est donc vrai par absence de champ, pas par un contrôle de la porte : règle et test dédiés en suivi. | Ajouter `zone_sheet` au parcours : sujet de suivi. |
| D11 | L'étiquette `PDF` est produite par le code avec `ref=lot_id` et pointe vers la fiche du lot. Le fichier PDF lui-même est hors périmètre. L'écran affiche l'étiquette désactivée avec « bientôt ». | Aucun constructeur de PDF pour Dalila. | — |
| D12 | La langue de l'écran (`request.language`, `"fr"` ou `"ar"`) s'écrit dans l'état avant le tour et commande le texte comme les libellés. La détection du texte saisi convertit toujours l'arabizi pour l'analyse, mais ne change plus la langue quand l'écran en impose une. `None` garde la détection. | Les libellés suivent la locale ; le texte de la réponse doit suivre les mêmes libellés. | Laisser la détection gagner : un visiteur sur `/fr` qui écrit en arabizi recevait une réponse arabe sous des libellés français. |
| D13 | `resume` rouvre une conversation gardée sans appeler le modèle : l'étape courante est redessinée par le code (`_advance`, `_done`, `_ranked_by_code`). Un identifiant inconnu ou expiré donne une conversation neuve avec un nouvel identifiant. | Un rechargement de page ne doit pas repartir de zéro, ni payer un appel de modèle pour réafficher un classement déjà calculé. | Rejouer le dernier tour : il faudrait garder le texte du visiteur, interdit par D7. |
| D14 | Le classement est calculé par le code **d'abord**. Sous `RANKED_TOP` candidats, aucun appel de modèle : le texte vient du code. À partir de trois, le modèle écrit l'introduction et la porte compare le classement de l'agent à celui du code. | Les mots du modèle seraient jetés sous trois candidats, et les faits doivent venir du code, pas de la sortie de l'agent. | Un appel de modèle dont on ignore le texte : coût sans effet, faits lus au mauvais endroit. |
| D15 | `MAX_CHOSEN_LOTS = 3` est réellement atteignable : à l'étape `done`, un autre lot affiché et non encore choisi peut être ajouté, jusqu'au plafond. Un lot choisi deux fois ou non affiché est refusé. | Un visiteur qui compare deux ou trois lots est le cas réaliste ; le modèle et l'étiquette `CHOIX` par lot existaient déjà. | `max_length=1` : jette un modèle qui marche et force un redémarrage pour comparer. |

**Dépendances.** #9, #12, #26, #29 et #111 sont closes. Ce lot n'utilise que `detect`, `arabizi_to_arabic` et
`rewrite_reply`, déjà présents dans `language/contract.py`, et n'utilise pas #29 (D9).

## U0 — Base et migration

- Branche reconstruite sur `origin/main` (`0e81573`) par cherry-pick des dix commits de la première version.
- Le commit qui déplaçait `grounding` dans `agent` est abandonné : `modules/grounding` (#147) reste la seule copie
  (D5). `gate.py` importe `modules.grounding.contract`.
- Migration racine `dalila_conversation_0001_schema.py` ajoutée : le module possède un dossier `migrations/` et
  une seule révision racine, comme `test_schema_isolation.py` l'exige.

**Validation :** `lint-imports`, puis `test_schema_isolation.py`, `modules/grounding`, `modules/agent`,
`modules/proc_assistant`, `modules/dalila_conversation` et `test_api_dalila_conversation.py`.

## U1 — `dalila_conversation` : corrections de revue

### U1a — Une surface signée est incertaine (R5)

`parse.py` : un signe collé au nombre (`+`, `-`, `−`, tirets et formes pleine chasse) donne `UNCLEAR`. Un signe
détaché (`- 5000`) reste un mot devant le nombre et donne 5000 ; un tiret après (`5000-`) reste incertain. Tests de
bornes : `-1`, `-5000`, `+5000`, `−5000`, `5000-`, `- 5000`, `1`, `10 000 000`.

### U1b — Trois lots réellement choisissables (R4)

`flow.py` : nouvelle branche `done` qui accepte un lot affiché et non choisi, refuse un doublon, refuse au
plafond. `choices.py` : à `done`, seuls les lots affichés non choisis sont proposés, plus « Recommencer ».
`tags.for_reply` émet déjà un `CHOIX` par lot choisi. Tests : 0→1, 2→3 acceptés ; à 3 refusé et plus de bouton
lot ; doublon refusé ; lot non affiché refusé.

### U1c — Le code classe d'abord, le modèle n'écrit qu'à partir de trois (R3)

`service._ranked` appelle `tools.rank_lots` avant tout appel de modèle. Sous `RANKED_TOP`, `_ranked_by_code`
écrit le texte honnête (`none_found` ou `fewer_than_three` avec `{n}`), `model_written=False`. À partir de trois,
le modèle écrit l'introduction ; `gate_problems(final_text, reply, ranking, agent_ranking)` refuse
`RANKED_MISMATCH` quand la sortie `rank_lots` de l'agent manque ou diffère du classement du code, et les cartes
restent celles du code. Tests : 0 et 2 candidats, zéro appel ; 3 (borne) et 4, un appel ; classement manquant ou
deux lots échangés, repli et cartes comparées champ par champ.

### U1d — La locale de l'écran commande la langue (R1)

`ConverseRequest.language` (`"fr"`, `"ar"` ou `None`). Renseigné, il s'écrit dans l'état avant le tour
(`script` déduit) et ne change plus avec le texte saisi. `None` garde la détection. Tests : écran arabe sur un
bouton, écran français avec texte arabe, `None` conserve la détection, langue gardée au tour suivant, `"en"`
refusé en 422.

### U1e — Une conversation gardée reprend, elle ne redémarre pas (R2)

`ResumeRequest` et `contract.resume` ; `service.resume` ne fait aucun appel de modèle, redessine l'étape
(`governorate`, `zone`, `area` par `_advance` ; `done` par `_done` ; `ranked` par `_ranked_by_code`, qui rafraîchit
`shown_lot_ids`) puis `memory.save` (expiration glissante). Un identifiant inconnu ou expiré donne un état neuf et
un nouvel identifiant ; une panne du magasin reste une réponse du code. `health()` ne liste que les fonctions du
contrat : `converse`, `resume`, `forget`. Tests : reprise à `area`, à `ranked` sans modèle, à `done` avec les choix
gardés, identifiant inconnu, autre appareil, arabe, panne du magasin, expiration à la borne du TTL.

**Validation :** `python -m pytest modules/dalila_conversation -x -q && lint-imports`.

## U2 — `app` : route de reprise, langue transmise

`POST /dalila/conversation/resume` (`ResumeRequest` → `contract.resume`), déclarée avant le `DELETE`.
`platform/app/access.py` : route `PUBLIC`, comme le tour et l'oubli. POST et non GET parce que `apiGet` ne porte
pas l'en-tête d'appareil et que `apiPost` porte déjà un corps ; le POST ne change que l'expiration.

**Validation :** `test_api_dalila_conversation.py` et `test_access.py` (la matrice littérale liste la nouvelle
clé et son total).

## U3 — `web` : locale envoyée, reprise au chargement

- `web/lib/dalila-conversation.ts` : `RequestBody.language`, `buildRequest({..., language})` qui le pose
  toujours, `buildResume({deviceId, conversationId, language})` qui rend `null` si un identifiant ne passe pas
  son motif.
- `web/app/[locale]/(dalila)/dalila/actions.ts` : champ caché `language` lu par `converse` ; action `resume`.
- `web/components/dalila/resume.ts` : une tentative de reprise par montage, jamais de boucle ; l'identifiant neuf
  renvoyé par l'API est gardé.
- `web/components/dalila/conversation.tsx` : champ caché `language`, état « reprise » à la place du bouton
  « Commencer », bouton « Commencer » si la reprise échoue.
- Textes `dalila.conversation.resuming` dans `fr.json` et `ar.json`.

**Validation :** `npx vitest run tests/dalila-conversation.test.ts tests/dalila-conversation-screen.test.tsx`
et `npm run typecheck`.

## U4 — Documentation

Ce fichier, corrigé sur `main` (`0e81573`) et sur les corrections ci-dessus.

## Règles et calculs introduits, et leurs tests de bornes

| Règle / calcul | Nature | Test de bornes |
|---|---|---|
| `RANKED_TOP = 3` (= `default_top`) | interne (équipe, `to_confirm`) | égalité avec la configuration ; candidats 0/2/3/4 |
| `MAX_CHOSEN_LOTS = 3` | recommandation | 0→1 et 2→3 acceptés ; à 3 refusé, plus de bouton lot ; doublon refusé ; lot non affiché refusé |
| Surface : `1 ≤ area ≤ MAX_REQUESTED_AREA`, sans signe | recommandation | 0 refusé, 1 accepté, MAX accepté, MAX+1 refusé ; `-1`, `-5000`, `+5000`, `−5000` incertains ; `- 5000` accepté (signe détaché) |
| Le modèle n'est appelé que si `candidates >= RANKED_TOP` | interne | 0 et 2 : zéro appel ; 3 (borne) et 4 : un appel |
| `RANKED_MISMATCH` si le classement de l'agent manque ou diffère | interne | manquant ; deux lots échangés ; identique : aucun problème |
| `request.language` prime, `None` garde la détection | interne | `fr`, `ar`, `None` ; `"en"` → 422 |
| `resume` sans modèle ; identifiant inconnu → conversation neuve | interne | aucun appel ; identifiant inconnu ; autre appareil ; expiration à la borne du TTL |
| Identifiant d'appareil de 16 à 64 caractères | interne | 15 / 16 / 64 / 65 (API et web) |
| Texte ≤ 500 caractères | interne | 500 / 501 |
| Inactivité (1800 s par défaut) | interne | à `ttl-ε` présent, à `ttl` absent ; reprise qui repousse l'expiration |
| Issue selon le nombre de candidats (0 / 1–2 / 3) | code | candidats 0, 2, 3, 4 |
| Ordre des ex æquo | de `dalila_tools` | `test_tie_order_follows_tie_break` |

Aucune de ces constantes n'est une règle légale ; chacune porte sa nature dans le README du module.
Les étiquettes `ZONE`, `LOT`, `PDF` et `CHOIX` sont des objets `Tag` structurés, produits par le code.

## Écart avec `docs/PLAN.md`

`docs/PLAN.md:119` décrit des balises en ligne `[[ZONE]]`, `[[LOT]]`, `[[CHOIX]]`, `[[PDF]]`. Le code émet des
objets `Tag` (`kind`, `ref`) dans la réponse : même intention, forme différente, plus simple à valider et à rendre.
Cet écart est assumé ; `docs/PLAN.md` n'est pas modifié par ce lot.

## Ce que les règles d'or interdisent ici

1. Le modèle ne produit jamais un identifiant de lot, une surface, un score, un rang, un compte, un prix ni une
   date dans la réponse visible : tout vient de `rank_lots`, copié par le code (D4, D14).
2. Le modèle ne choisit aucun paramètre d'outil : les huit entrées sont dans le contexte (D2) et les nombres
   saisis sont lus par `parse.py` (D3).
3. Le modèle n'écrit ni étiquette ni unité. Les étiquettes viennent de `tags.py`, les unités ne sont pas énoncées.
4. Le texte brut du visiteur n'est pas envoyé au modèle à l'étape de classement, et aucun texte n'est stocké (D7) ;
   la reprise relit le même état.
5. Aucune réservation, soumission, notification ni contact d'AFI : `CHOIX` ne consigne qu'une préférence (BF18).
6. Les pages et documents sont des données ; rien dans ce lot ne les lit.
7. Aucune clé ni URL avec un identifiant dans le dépôt ; TTL et Redis viennent de `.env`.
8. `data/rassed/raw/` et le dump Dalila ne sont pas touchés.
9. Aucun test sauté (`AFI_TESTS_FORBID_SKIPS=1`) ; le test Redis est marqué `redis` comme son voisin.

## Ce qui pourrait casser en silence

- **Deux copies du contrôle de fondement.** Si le déplacement vers `agent` revient, `lint-imports` reste vert ;
  le `grep` de validation est la garde.
- **Signature de `gate_problems`.** Un appelant qui passe deux fois le même classement rendrait
  `RANKED_MISMATCH` inatteignable ; le test « deux lots échangés » est la garde.
- **Double lecture de `rank_lots`** à partir de trois candidats (code puis agent). Les données sont statiques et
  l'outil en lecture seule ; si elles changent entre les deux, le repli est le texte du code, jamais une erreur.
- **Reprise après un changement de données.** `shown_lot_ids` est rafraîchi ; un lot choisi avant peut ne plus
  être affiché, mais `chosen_lot_ids` est gardé et les boutons n'offrent que des lots affichés non choisis.
- **Langue imposée contre arabizi.** Sur `/fr`, un visiteur qui écrit en arabizi reçoit désormais du français :
  voulu. Le chemin `None` (anciens clients, tests) garde la détection.
- **Boucle de reprise.** Une seule tentative par montage ; une panne rend un nouvel identifiant, puis le bouton
  « Commencer ». Aucun nouvel essai automatique.
- **Équilibrage des shards.** Les nouveaux fichiers de test ne sont pas dans `scripts/test_durations.json` ; c'est
  sans effet, et le fichier n'est pas régénéré ici.
- **« Aucun prix ne diffère » vaut par absence** (D10), pas par un contrôle : le suivi doit le rendre explicite.

## Sujets de suivi (hors #30)

1. **Prix sur les cartes** : sa propre règle de porte et son test (D10).
2. **Deux trous de la porte** : un fait de lot dont la valeur égale le compte est ignoré (`gate.py`, le test
   `display in allowed`), et le contrôle par sous-chaîne peut produire de faux positifs (un identifiant contenu
   dans un autre nombre).
3. **Question de secteur** : table secteur → `nature_code` et décision produit (D9).
4. `agent` : un nombre saisi lie toutes les entrées liables (`agent/tools.py`).
5. Dalila : PDF de la fiche de lot derrière l'étiquette `PDF`.
6. Dalila : limitation de débit sur la route publique.
7. Données : noms de gouvernorat (aucune colonne aujourd'hui).

## Plan de recette (avant staging)

- **Chemin heureux :** `/fr/dalila` → gouvernorat → zone → « 5000 m2 » → 3 cartes ; identifiants, surfaces et
  scores comparés à un appel direct de `rank_lots` ; aucun prix ; PDF désactivé.
- **Même parcours en `/ar/dalila` :** RTL, libellés arabes, `٥٠٠٠` donne les mêmes lots ; le champ caché
  `language` vaut `ar`.
- **Arabizi :** sur `/fr`, « n7eb 5000 m2 » lit la surface et répond en français ; sans locale, il répond en
  écriture arabe.
- **Données minces :** zone à 2 lots → 2 cartes et le compte honnête, sans appel de modèle ; zone à 0 lot →
  texte « aucun lot » plus les boutons d'élargissement.
- **Saisie invalide :** « 5,5 ha », « 5000 ou 6000 », « -5000 » → question de reformulation ; 501 caractères → 422.
- **Choix multiples :** trois lots cochés l'un après l'autre, trois étiquettes `CHOIX`, puis seulement
  « Recommencer ».
- **Mémoire :** rechargement de la page → `POST /resume` réaffiche l'étape courante sans appel de modèle ; autre
  profil → rien ; au-delà du TTL → nouveau départ ; « Recommencer » efface.
- **Modèle indisponible :** réponse du code avec les 3 cartes et `model_written=false`, jamais 500.
- **Fondement :** modèle factice renvoyant « Le lot 1001 offre 4002 » → repli, trace `lot_value_in_prose` ;
  classement de l'agent différent → `ranked_mismatch` et cartes du code.
