# Plan #241 : voix OpenAI par langue et par produit (module `voice`, puis câblage `inference`)

## Résumé
L'adaptateur OpenAI, `openai.tts` et `OPENAI_VOICES` viennent de la PR #247 (branche issue-16, fusionnée
sur `main`). Ce travail est de la donnée et des tests, sans nouvelle surface typée :
`VoiceChoice.provider_voices` accepte déjà `openai`.

## Prérequis et ordre
0. Question ouverte pour un humain, signalée sur l'issue avec `kata comment` : quelle voix OpenAI par
   langue et par produit. Les voix OpenAI ne sont pas liées à une langue : c'est un choix produit.
   Placeholders proposés, à confirmer : fr=`coral`, ar=`sage`, en=`alloy`. Chaque nom doit être en
   minuscules et appartenir à l'ensemble de #247 (alloy, ash, ballad, coral, echo, fable, nova, onyx,
   sage, shimmer, verse).
   `aeb` (derja) : AUCUNE entrée `openai`. Tapra est la seule voix derja, et le commentaire de
   `voices.yaml` le dit.
1. Unité A (`voice`) : indépendante de #247, peut atterrir sur `main`.
2. Unité B (tests de câblage `inference`) : après #247. La branche est rebasée sur `main` une fois #247
   fusionnée ; pas d'empilement sur la branche #247.
3. Unité C (`docs`/QA) : en dernier.

## Unité A : table des voix (`platform/modules/voice/`)
- Fichiers : `voices.yaml`, `tests/test_voices.py` (mise à jour des égalités exactes), nouveau
  `tests/test_openai_voices.py`, `tests/test_engine.py` (mise à jour de `:368-372`).
- Contrat : inchangé (`voices.py:28` `VoiceChoice.provider_voices`, `contract.py` intact).
- YAML :
  - Ajouter `provider_voices: {openai: <nom>}` aux entrées par défaut `fr`, `ar` et `en`.
  - Une surcharge produit remplace tout le choix, `provider_voices` inclus (`voices.yaml:20`,
    `voices.py:3-4`). Donc répéter `openai` dans CHAQUE bloc produit qui nomme une langue :
    `dalila.ar` au minimum, plus tout bloc `rassed.*` ou `dalila.*` pour fr/ar/en. Garder les entrées
    `tapra` des blocs aeb, inchangées.
  - Ne pas ajouter `openai` aux blocs aeb.
- Tests à ajouter (les écrire d'abord, les voir échouer, puis modifier le YAML) :
  - `test_openai_voices.py::test_french_voice_is_openai_voice`, `::test_arabic_voice_is_openai_voice`,
    `::test_english_voice_is_openai_voice`
  - `::test_every_product_override_keeps_openai_entry` (boucle chaque produit x langue hors aeb :
    `voice_for(...).provider_voices["openai"]` existe)
  - `::test_dalila_arabic_override_does_not_lose_openai` (régression du piège « la surcharge remplace tout »)
  - `::test_derja_has_no_openai_voice_and_keeps_tapra` (frontière : aeb pour rassed et dalila donne
    `"openai" not in provider_voices` et `"tapra"` présent)
  - `::test_openai_voice_names_are_wellformed_and_known` (motif `^[a-z][a-z0-9_-]{1,31}$` et appartenance
    à un ensemble codé en dur `KNOWN_OPENAI_VOICES`, avec un commentaire pointant vers #247 ;
    l'unité B remplace l'ensemble codé en dur par un import)
  - `test_engine.py::test_synthesize_passes_openai_voice_to_speak_request` (utilise le faux
    `log.speak_requests` de `fakes.py`, vérifie `provider_voices["openai"]` par langue et par produit)
- Tests existants à modifier : `test_voices.py:18, :68, :130, :136` et `test_engine.py:368-372`. Les mettre
  aux nouveaux dictionnaires. Les nouveaux tests ci-dessus rendent cette mise à jour valide : ne pas
  modifier les anciennes égalités seules.
- VALIDATION : `cd platform && python -m pytest modules/voice -x -q && lint-imports`

## Unité B : preuve du routage (`platform/modules/inference/tests/`, après #247)
- Fichiers : nouveau `tests/test_voice_speak_openai_routing.py`. Réutiliser les fixtures de
  `test_openai.py` de #247.
- Contrat : exporter `OPENAI_VOICES` via `inference/contract.py`, pour que les tests `voice` puissent
  l'importer (seulement si #247 ne le fait pas déjà). Puis basculer `test_openai_voices.py` sur cet import.
- Tests, avec un registre local au test où `voice.speak` est `model: openai.tts` et
  `fallbacks: [azure.tts]`. Le registre sur disque n'est PAS modifié :
  - `test_french_reply_spoken_by_openai_with_chosen_voice`
  - `test_arabic_reply_spoken_by_openai_with_chosen_voice`
  Les deux vérifient que le faux point d'entrée OpenAI a reçu la voix de la table, et qu'AUCUNE tentative
  Azure n'a eu lieu (vérifier les tentatives/métriques, pas seulement « de l'audio est revenu »).
  - `test_azure_voice_name_still_refused_by_openai_adapter` (la garantie de #16 reste :
    `check_speak` lève `client` pour `fr-FR-DeniseNeural`)
  - `test_derja_still_falls_through_to_tapra` (aeb n'a pas d'entrée openai, la chaîne sert depuis le
    modèle suivant)
- VALIDATION : `cd platform && python -m pytest modules/inference modules/voice -x -q && lint-imports`

## Unité C : docs/QA
- Ce fichier de plan (français) et une section de recette : pour fr et ar, avec `voice.speak` pointé
  temporairement vers `openai.tts` dans un `.env` de dev ou une surcharge, vérifier que chaque réponse est
  de l'audio OpenAI, et que les journaux ne montrent aucune tentative Azure.
- VALIDATION : `cd platform && python -m pytest -x -q` (suite complète, `AFI_TESTS_FORBID_SKIPS=1`)

## Commits (préfixe module en minuscules)
`voice: openai voices per language and product (#241)`, `tests: openai.tts serves fr and ar without fallback (#241)`,
`docs: plan #241 (#241)`.

## Interdit par les règles d'or et ce plan
- Ne PAS activer `openai.tts` ni changer la chaîne par défaut de `voice.speak` dans `registry.yaml`.
  `openai.tts` est `enabled: false` avec un nom de modèle `to-confirm`, et le basculer envoie du texte
  interne à un fournisseur externe. C'est une décision humaine, hors de cette issue.
- Ne PAS affaiblir l'adaptateur : pas de retrait de `check_speak`, pas de repli sur une voix par défaut
  (c'est la garantie de #16).
- Ne PAS retirer azure ni tapra d'une chaîne. Ne PAS inventer de voix derja sur OpenAI.
- Aucune clé d'API dans le dépôt, aucune modification de `data/rassed/raw/`. Aucun fait produit par un
  LLM : aucun n'est introduit ici.
- Le retrait des données personnelles reste dans la porte. Rien ici ne le contourne.
- Les tests ne doivent pas être sautés et doivent affirmer le fournisseur qui répond, pas seulement
  « de l'audio ».

## Frontières et règles introduites
La seule règle est « une langue avec une voix `openai` doit avoir un nom connu, et la derja n'en a pas ».
Elle est couverte par le test de forme, le test de l'ensemble connu et le test aeb. Aucun seuil numérique.

## Ce qui pourrait casser silencieusement
- Un bloc de surcharge produit sans `openai` (Dalila ar) : l'adaptateur refuse et Azure répond, sans erreur.
- Un test qui passe parce que le repli a servi l'appel.
- Une faute de frappe ou une majuscule dans un nom de voix : le YAML passe mais le motif ou `check_speak`
  échoue à l'exécution. Le test de l'ensemble connu garde ce point.
- D'anciens tests d'égalité exacte modifiés pour coller au lieu d'être adossés à des tests échouant d'abord.
- Atterrir B avant #247 : les imports de `OPENAI_VOICES` et `openai.tts` échouent.
- Changer le routage de `registry.yaml` : `inference/tests/test_registry.py:202, :246` épinglent la chaîne
  à `["azure.tts", "tapra.tts"]`, donc un changement là-bas signifie que le routage a été altéré par erreur.
- Choisir les voix sans un humain : les placeholders ne sont pas approuvés.

## Recette manuelle (unité C)
1. Dans un `.env` de dev (jamais commité), router `voice.speak` vers `openai.tts`, `enabled: true`, avec
   une clé OpenAI de test.
2. Prononcer une phrase française puis une phrase arabe ; vérifier que l'audio revient et que les
   journaux `speak_cost` nomment `openai.tts` sans ligne `azure.tts`.
3. Remettre le `.env` et le registre d'origine.

## Plan de recette (QA)
Préalable : une personne confirme les voix OpenAI (placeholders : fr=`coral`, ar=`sage`, en=`alloy`).
Rien n'est changé dans `registry.yaml` : l'essai se fait avec une surcharge locale, jamais commitée.
1. Dans un `.env` de dev (clé OpenAI de dev uniquement, jamais dans le dépôt), pointer `voice.speak` vers
   `openai.tts` avec `fallbacks: [azure.tts, tapra.tts]` (copie locale du registre).
2. Rassed, réponse en français : l'audio est servi par OpenAI avec la voix `coral` ; `fallback_used=false`.
3. Rassed et Dalila, réponse en arabe : voix `sage` ; aucune tentative Azure dans les journaux ni les métriques.
4. Derja (aeb) : OpenAI refuse (pas de voix), Azure puis Tapra répondent ; aucun appel HTTP vers OpenAI.
5. Un texte confidentiel reste bloqué par la porte de garde avant tout appel OpenAI.
6. Remettre la surcharge à zéro ; vérifier `git diff` : `registry.yaml` inchangé.
