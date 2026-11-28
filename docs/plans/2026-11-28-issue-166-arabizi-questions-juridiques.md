# Rassed: questions en arabizi sur l'assistant juridique

- **Issue:** #166 (bloquée par #157, fermée le 2026-11-28, PR #201)
- **Statut:** plan figé avant le code
- **Module touché:** `platform/modules/proc_legal_assistant` uniquement (aucun changement de `contract.py`,
  de `AskRequest` ni de `AssistantAnswer`)
- **Base:** `main` @ `311ac5c`
- **Date:** 2026-11-28

## Contexte

L'assistant juridique (#49) ne lit pas l'arabizi (tunisien en lettres latines, chiffres pour certaines lettres).
Le briefing le fait via le module `language`. Une question juridique en arabizi doit atteindre la même route avec
les mêmes faits que ses versions en français, arabe, tunisien en écriture arabe et anglais, et la réponse doit
être en arabe (modèles de texte du code), comme sur le briefing.

## Décisions (ne pas rouvrir pendant l'implémentation)

| # | Décision | Pourquoi | Alternatives écartées |
|---|---|---|---|
| D1 | Lire l'arabizi **directement** dans `parsing.py` / `nature.py`; les mots-clés recopient `proc_conversation/cues.py` et un test de parité garde les deux chemins alignés. | Déterministe et local. Un trou de lexique donne « demander », jamais un faux fait. | Convertir avec `arabizi_to_arabic` puis analyser: le convertisseur laisse `safka` / `achghal` en latin. `refine=True` interdit (règle d'or 1). |
| D2 | Les mots « mille / million / alf / k… » **multiplient exactement** (`Decimal`). Un multiplicateur flou donne **une question** (`amount_ambiguous`), jamais ×1. | Erreur d'un facteur 1000 sur le fait qui choisit la procédure, déjà présente en fr/ar/en. | Les ajouter comme simples marqueurs de devise: 350 DT confiant et mauvaise procédure. |
| D3 | `md`, `mdt`, `mil`, `milliard`, `مليار`, `bn` **demandent** (`amount_ambiguous`). | « MD » peut valoir milliers ou millions de dinars; deviner violerait la règle d'or 1. | Lire `MDT` comme million: choix produit, à confirmer par AFI. |
| D4 | Un `aeb` détecté avec confiance (toute écriture) donne la réponse en `ar` (modèles arabes du code). Pas de `aeb` dans `LANGS`, `TEXTS` ni les `Literal`. Une question courte à faible confiance garde la langue de l'écran. | Règle existante (`languages.py`); les phrases juridiques viennent de modèles du code, pas du modèle de langage. | Ajouter des modèles `aeb`: environ 290 lignes de `TEXTS`, les notes, les `Literal` et l'écran web. Écart avec le texte de l'issue: à signaler au product owner. |
| D5 | Le bug « mille / million lu comme ×1 » est traité d'abord, dans un commit à part (U1). | Il touche toutes les langues et pèse plus que l'arabizi. | L'enterrer dans #166. |
| D6 | Aucun changement de `contract.py`; aucun nouvel import entre modules. | Surface publique inchangée. | n/a |

## Unités de travail

- **U1 — montants avec multiplicateur** (`parsing.py`): après un nombre, `mille|milliers?|k|thousands?|alf|alef|alaf|laf|الف|الاف`
  multiplie par 1 000; `millions?|malyoun|malioun|mlayen|مليون|ملايين` par 1 000 000; `md|mdt|mil|milliards?|مليار|bn`
  demandent. Un entier groupé avec un multiplicateur (`350 000 mille`) demande. Un mot sans nombre ne donne aucun montant.
- **U2 — références arabizi** (`parsing.py`): `fasl` (article), `safka|safqa|sa9a|sfa9a` (marché), `9ist|qist` (lot);
  un chiffre collé à une lettre latine (`mta3`, `9adeh`, `3la`) est une lettre, pas un nombre; `350k`, `350dt`, `dt350` restent des montants.
- **U3 — nature et marqueur informatique** (`nature.py`): `achghal`, `tazwid`, `i9tina`, `khadamet`, `dirasa`, `i3lamia`, `mouch i3lamia`…
- **U4 — langue de réponse** (`languages.py`, `service.py`): `reply_language(chosen, detected, screen)`:
  choix explicite, puis anglais confiant, puis tunisien confiant (toute écriture) donne `ar`, sinon l'écran.
- **U5 — tests d'équivalence** : mêmes route et faits pour la même question en cinq langues, avec et sans mémoire, plus un test d'API.
- **U6 — README du module.**

## Ce que les règles d'or interdisent ici

- Aucun modèle de langage dans l'analyse, les montants, la nature ni la détection de langue.
- Aucun montant deviné: multiplicateur flou, entier groupé avec multiplicateur ou plusieurs montants candidats donnent `needs_input`.
- Le montant n'est jamais stocké dans l'état de conversation (R11 de `memory.py` inchangée).
- Aucune phrase juridique écrite par un modèle; citations (article et version) inchangées.

## Scénarios de test (cinq formulations chacun, mémoire active et inactive)

- S1 procédure: travaux à 350 000 DT (`chnowa el procedure mta3 safka ta3 achghal b 350 alf dinar?`) → 350000, procédure simplifiée.
- S2 article: « que dit l'article 50 » (`chnoua ygoul el fasl 50?`).
- S3 marché et lot: « où en est le marché 12, lot 2 » (`win wselt el safka 12 9ist 2?`).
- S4 borne: travaux à 200 000 DT (`200 alf`) → `boundary` et `procedure_on_bound` dans toutes les langues.
- Bornes: marché `9999` oui / `10000` non; lot `99` oui / `0` non; 199 999 / 200 000 / 200 001 avec multiplicateur.

## Plan QA après fusion (staging)

1. Écran juridique en français: poser les cinq formulations de S1; même procédure, même 350 000 DT, réponse arabe pour l'arabizi.
2. `chnoua ygoul el fasl 50?` avec mémoire, puis `w el safka 12?`.
3. `1,5 MDT travaux`: l'assistant demande le montant (ni 1,5 DT ni 1 500 000 DT).
4. `200 alf dinar achghal`: mention « sur un seuil, à confirmer par une personne ».
