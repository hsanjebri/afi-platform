# Plan #268 — La conversation guidée de Dalila répond en anglais, allemand et turc

**Statut :** à implémenter. **Complexité :** moyenne. **Base examinée :** `5bddd1f`. **Périmètre :** la surface
typée et les textes de `dalila_conversation` pour `en`, `de`, `tr`, la porte de fondement étendue à ces langues,
la langue de la réponse parlée, et le mapping locale→langue côté web. Hors périmètre : les locales du site
(routeur i18n, `messages/*.json`, chrome des pages), qui appartiennent à #32.

Sur cette machine l'interpréteur par défaut est 3.11 et le projet le refuse : chaque commande de validation
ci-dessous s'exécute réellement sous `uv run --python 3.12 --extra dev python -m pytest …` depuis `platform/`.
Les formes `python -m pytest …` données par unité sont la forme canonique du dépôt.

## Résultat attendu et décisions

Un visiteur dont l'écran est en `en`, `de` ou `tr` reçoit la question, les textes de code, l'introduction et les
libellés de boutons dans cette langue, avec exactement les mêmes `ranked`, `candidates`, `tags` et
`shown_lot_ids` qu'en français. Les faits restent calculés par le code ; le modèle n'écrit qu'une introduction
soumise à la porte.

1. **`Lang` à cinq valeurs** dans `contract.py` : `fr, ar, en, de, tr`. `LANGUAGES` pilote le validateur des
   libellés et la projection `insights` (qui dérive déjà de `dalila.LANGUAGES`).
2. **Noms propres non traduits.** Zones et gouvernorats n'ont que `name_fr`/`name_ar` (`dalila_tools/models.py:158`,
   `governorates.py:19`, `governorates.yaml` en `to_confirm`). En `en/de/tr`, le libellé reste le nom enregistré
   (français, à défaut arabe), seul le préfixe générique est traduit (« Zone », « Governorate », « Lot »).
   Aucun nom inventé, aucune traduction automatique, aucune clé ajoutée au YAML.
3. **`RankedLotView` garde `zone_name_fr`/`zone_name_ar`.** Pas de champ `zone_name_en` : aucune source. L'écran
   choisit, comme aujourd'hui (`web/components/dalila/ranked-lots.tsx:11` retombe déjà sur le français).
4. **Porte étendue, pas contournée.** Les mots-nombres allemands et turcs sont ajoutés à la porte en portée de
   langue (jamais dans les ensembles partagés « toute langue » : le turc `on` et le français `on`/l'anglais `on`
   contamineraient toutes les réponses). Les unités et quantificateurs vagues de/tr rejoignent les ensembles
   partagés, sans collision lexicale fr/en.
5. **Réponse parlée :** `ConverseReply` porte sa `language` ; `spoken._speak` synthétise dans cette langue.
   `voices.yaml` n'a pas de voix `de`/`tr` : `voice.synthesize` renvoie `None` et la réponse reste écrite — jamais
   lue avec une voix française. L'heuristique `spoken.reply_language` (script → fr/ar) est supprimée.
6. **Détection :** `en → en`, `de → de`, `tr → tr` dans `_DETECTED` ; tout latin inconnu reste `fr`. La locale de
   l'écran continue de gagner sur le texte tapé.
7. **Web :** `Lang` à cinq valeurs, `conversationLanguage(locale)` totale (renvoie la locale si connue, sinon
   `fr`), `labelOf` avec chaîne de repli `langue → fr → ar → première valeur`. `routing.ts` et `messages/*.json`
   ne bougent pas : c'est #32 qui ouvre les locales. Ce mapping total fait que #32 n'aura aucune retouche à faire ici.

## Unités de travail, dans l'ordre

### U0 — Plan (commit documentaire)
Fichier : `docs/plans/2026-11-29-issue-268-dalila-conversation-en-de-tr.md` (ce document, en français).
Validation : `git diff --stat` (rien à exécuter).

### U1 — `grounding` : mots-nombres et unités allemands et turcs, porte en portée de langue
Fichiers :
- `platform/modules/grounding/lexicon.py` : `NUMBER_WORDS_DE`, `NUMBER_WORDS_TR` (hors `NUMBER_WORDS` partagé,
  commentaire sur la collision `on`), `UNIT_WORDS_DE`/`_TR` fusionnés dans `UNIT_WORDS`, quantificateurs vagues
  de/tr fusionnés dans `VAGUE_QUANTIFIERS`.
- `platform/modules/grounding/numerals.py` : `_LANGUAGES += ("de", "tr")` ; branches `de`/`tr` dans
  `is_number_word` ; `word_problems(segment, language=None)` ajoute le contrôle de mot-nombre en portée de
  langue (mots simples et formes jointes), `_info` reste indépendant de la langue.
- `platform/modules/grounding/reply.py` : `grounding_problems(text, facts, language=None)` transmet la langue.

Contrat typé modifié (réexporté par `grounding/contract.py`, même nom) :
```python
def grounding_problems(text: str, facts: Sequence[Fact], language: str | None = None) -> list[str]
def word_problems(segment: str, language: str | None = None) -> list[str]
def is_number_word(word: str, language: str | None = None) -> bool   # accepte "de", "tr"
```

Tests à ajouter :
- `platform/modules/grounding/tests/test_numerals_de_tr.py` : `drei`, `üç`, `ein`, `bir` détectés avec leur
  langue ; `on`/`un`/`one` non détectés en fr/en ; `Hektar`, `Quadratmeter`, `metrekare`, `yıl` en unité après
  une valeur ; `birkaç`/`mehrere` en quantité vague ; mot inconnu → `ValueError` conservé pour `ja`.
- `platform/modules/grounding/tests/test_gate_language_scope.py` : mêmes phrases avec `language=None` (aucun
  faux positif fr/en), et `"3 Hektar"` → `unit_after_value`.

VALIDATE : `cd platform && python -m pytest modules/grounding -x -q`
(réel : `cd platform && uv run --python 3.12 --extra dev python -m pytest modules/grounding -x -q`)
Pas de `lint-imports` : aucun import inter-modules ajouté.

### U2 — `dalila_conversation` : surface typée à cinq langues, textes, boutons, prompt, porte câblée
Fichiers :
- `contract.py` : `Lang`, `LANGUAGES`, literals `DialogueState`/`ConverseRequest`/`ResumeRequest`/
  `SpokenRequest`, validateur `ChoiceOption` (« a label is written in every language »), `ConverseReply.language`.
- `texts.py` : `en`, `de`, `tr` pour les 15 clés (`DALILA_TEXTS` 6, `RANK_QUESTION` 1, `TEXTS` 9) — sans chiffre
  dans `DALILA_TEXTS`, `{n}` conservé dans `fewer_than_three`.
- `choices.py` : `_option(key, *, fr, ar, en, de, tr, value)` ; libellés génériques traduits (« All zones »,
  « Restart », « Lot {id} », « Zone {k} », « Governorate {k} ») ; noms enregistrés repris tels quels pour en/de/tr.
- `spec.py` : prompt système `en`/`de`/`tr` (même interdiction : ni chiffre, ni unité, ni mot de quantité) ;
  `build_spec` accepte `LANGUAGES` (import paresseux depuis `contract` pour éviter le cycle contract→service→spec) ;
  `ValueError` hors des cinq.
- `service.py` : `_DETECTED` (`en→en`, `de→de`, `tr→tr`) ; `gate.gate_problems(..., state.language)` ; les 7
  constructions de `ConverseReply` renseignent `language` ; `_with_language` inchangé (ar→arabic, sinon latin).
- `gate.py` : `gate_problems(final_text, reply, ranking, agent_ranking, language=None)` transmet à
  `grounding_problems`.
- `tests/conversation_helpers.py` : helper `labels(fr, ar, en, de, tr)` et `stub_agent(..., language=...)`.

Contrat typé ajouté/modifié :
```python
Lang = Literal["fr", "ar", "en", "de", "tr"]
LANGUAGES: tuple[Lang, ...] = ("fr", "ar", "en", "de", "tr")
class DialogueState:    language: Lang = "fr"
class ConverseRequest:  language: Lang | None = None
class ResumeRequest:    language: Lang | None = None
class SpokenRequest:    language: Lang | None = None
class ChoiceOption:     labels: dict[str, str]      # set(labels) == set(LANGUAGES), aucun blanc
class ConverseReply:    language: Lang
def build_spec(language: str = "fr") -> AgentSpec
def gate_problems(final_text, reply, ranking, agent_ranking, language: str | None = None) -> list[str]
```

Tests à ajouter / modifier :
- `tests/test_catalogues.py` : les 15 clés de `DALILA_TEXTS`/`RANK_QUESTION`/`TEXTS` ont exactement les cinq
  langues, aucune valeur vide ; `DALILA_TEXTS` sans chiffre dans les cinq langues.
- `tests/test_language_en_de_tr.py` : `ConverseRequest(language=…)` accepté pour en/de/tr et stocké ;
  `script == "latin"` ; la réécriture arabe n'est pas appelée (espion sur `language.rewrite_reply`) ; une locale
  `en` garde l'anglais sur un texte français tapé ; un texte allemand sans locale met `de`.
- `tests/test_parity_en_de_tr.py` (Done-when) : même parcours `governorate:10 → zone:1 → 5000` en fr, en, de,
  tr ; `ranked`, `candidates`, `tags`, `shown_lot_ids` identiques, seuls `text`/`labels`/`language` diffèrent.
  Paramétré sur 0, 1, 2 et 3+ candidats (bords de `RANKED_TOP`) pour couvrir `none_found` et
  `fewer_than_three` (`{n}`).
- `tests/test_spec_languages.py` : `build_spec` pour les cinq langues, prompt non vide et marqueur de langue ;
  `build_spec("ja")` → `ValueError`.
- `tests/test_gate_languages.py` : introduction propre en en/de/tr acceptée ; `"Drei passende Grundstücke"` et
  `"Üç parsel"` refusés → `intro_fallback` de la langue.
- `tests/test_choices.py:34` : `set(option.labels) == set(LANGUAGES)`, et le libellé `en` d'une zone est le nom
  enregistré (`"Zone du port"`), jamais une traduction inventée.
- `tests/test_dialogue_state.py`, `test_contract.py`, `test_restate.py`, `test_resume.py` : fixtures de libellés
  et locales mises à cinq langues.

VALIDATE : `cd platform && python -m pytest modules/dalila_conversation -x -q && cd platform && lint-imports`
(réel : `uv run --python 3.12 --extra dev python -m pytest …` puis `uv run lint-imports`).

### U3 — Réponse parlée dans la langue de la réponse
Fichiers : `spoken.py` (`_speak` lit `reply.language` ; suppression de `reply_language`),
`tests/test_spoken.py` (fixtures cinq libellés, test de script supprimé), `tests/test_spoken_languages.py`.
Tests : en → `voice.synthesize` reçoit `"en"` ; de/tr → `voice.synthesize` renvoie `None` (pas de voix) →
`audio_b64 is None`, `spoken is False`, texte intact ; `match_choice` reste correct avec cinq libellés
(« Sfax »/« Sousse »), un libellé partagé entre langues donne `None` plutôt qu'un mauvais bouton.

VALIDATE : `cd platform && python -m pytest modules/dalila_conversation/tests/test_spoken.py modules/dalila_conversation/tests/test_spoken_languages.py -x -q`

### U4 — Route HTTP et projection `insights`
Fichiers : `platform/app/tests/test_api_dalila_conversation.py` (`KEYS` gagne `language` ; en/de/tr → 200 et
texte dans la langue ; parité fr/en/de/tr sur `ranked`/`candidates`/`tags` ; locale inconnue `ja` → 422),
`platform/modules/insights/tests/test_dalila_projection.py` (la langue inconnue devient `ja` ; en/de/tr conservés
dans les attributs).

VALIDATE : `cd platform && python -m pytest app/tests/test_api_dalila_conversation.py modules/insights/tests/test_dalila_projection.py -x -q`

### U5 — Web : `Lang` à cinq valeurs et mapping locale→langue total
Fichiers : `web/lib/dalila-conversation.ts` (`Lang`, `Reply.language`, `conversationLanguage(locale: string): Lang`,
`labelOf` avec repli), `web/components/dalila/conversation.tsx` (les deux `locale === "ar" ? "ar" : "fr"`),
`web/tests/dalila-conversation.test.ts` (fixtures `labels` à cinq clés, cas en/de/tr), et
`web/tests/dalila-conversation-screen.test.tsx` si ses assertions portent sur la langue envoyée.
Contrat typé :
```ts
export type Lang = "fr" | "ar" | "en" | "de" | "tr";
export const LANGUAGES: readonly Lang[];
export function conversationLanguage(locale: string): Lang;   // locale connue, sinon "fr"
export function labelOf(option: ChoiceOption, language: Lang): string;  // langue → fr → ar → 1re valeur
```
`web/i18n/routing.ts`, `web/messages/*.json`, les pages `app/[locale]/…` : **non modifiés** (#32).

VALIDATE : `cd web && npx vitest run tests/dalila-conversation.test.ts tests/dalila-conversation-screen.test.tsx && npm run typecheck`

## Ordre de livraison
U0 → U1 → U2 → U3 → U4 → U5. U2 dépend de la signature de U1 (porte) ; U3 dépend de `ConverseReply.language`
(U2) ; U4 dépend de U2 et U3 ; U5 dépend de U2 (libellés à cinq clés) mais se valide seul. Chaque commit laisse
la suite verte : U1 est sans effet de comportement (défaut `language=None`), U2 élargit et câble d'un seul tenant,
de sorte qu'aucun commit intermédiaire n'accepte `de`/`tr` avec un `spec.build_spec` qui lève.

## Règles et calculs : tests et bords
Cette évolution n'introduit **aucun seuil ni calcul nouveau**. Les bords à couvrir sont ceux que la langue
traverse : `RANKED_TOP = 3` (0, 1, 2, 3+ candidats) dans les cinq langues avec parité des faits, `MAX_CHOSEN_LOTS`
(boutons de lots restants), `DALILA_TEXTS` sans chiffre dans les cinq langues, `area_band` inchangé. La porte
gagne des entrées lexicales : chaque entrée ajoutée est testée positive dans sa langue et négative en fr/en.

## Ce que les règles d'or interdisent ici
- **Aucun nom propre traduit ni inventé** : zones et gouvernorats restent les données enregistrées (`to_confirm`),
  pas de nouvelle clé YAML, pas de traduction automatique de toponymes.
- **Aucun affaiblissement de la porte** pour faire passer de/tr : pas de suppression de contrôle, pas de repli
  silencieux ; un refus donne le texte de code, jamais la prose du modèle.
- **Aucun fait écrit par le modèle** : compteur, identifiants de lots, surfaces et scores restent sur les cartes,
  copiés par le code ; les prompts gardent l'interdiction de chiffre et d'unité.
- **Aucun appel de modèle supplémentaire** : pas de traduction par LLM, les textes sont des constantes de code.
- **Aucune donnée confidentielle ou personnelle** n'entre dans un prompt : seuls `RANK_QUESTION` et le contexte
  codé existants, inchangés.
- **Rien n'est envoyé ni réservé** : le texte `done` conserve « une personne de l'AFI décide » dans les cinq langues.
- **Pas de clé, pas de secret**, `data/rassed/raw/` intact.

## Ce qui pourrait casser silencieusement
1. **Collision lexicale de la porte.** Mettre `on` (tr) ou `ein` (de) dans les ensembles « toute langue »
   déclencherait `number_word` sur « on » français/anglais : toutes les introductions retomberaient, sans erreur.
   Les listes de/tr restent en portée de langue, avec test négatif fr/en.
2. **Vocabulaire fermé d'`insights`.** `projection.DALILA_LANGUAGES` dérive de `dalila.LANGUAGES` : élargir fait
   apparaître `de`/`tr` dans les tableaux de bord. Le test `test_unknown_step_and_language_dropped` utilise `en`
   comme langue inconnue et casse : à basculer sur `ja`, et vérifier qu'aucun écran n'affiche un code non libellé.
3. **`ConverseReply.language` obligatoire** : les 7 constructions de `service.py` et les fixtures de test
   (`test_spoken.py`) doivent le fournir ; le type web `Record<Lang, string>` ne compile plus tant que les
   libellés n'ont pas cinq clés — l'ordre U2 → U5 l'évite.
4. **`match_choice` avec cinq libellés** : plus de libellés, donc plus de quasi-égalités ; un ex æquo donne `None`
   (texte tapé) et non un mauvais bouton. À couvrir pour ne pas changer le comportement vocal fr/ar.
5. **Détection** : `en` ne retombe plus sur `fr` — une phrase anglaise sans locale change désormais la langue de
   la conversation (voulu), mais une mauvaise détection peut basculer en cours de route ; la locale de l'écran
   garde la priorité (test dédié).
6. **Allemand/turc atteignent le modèle** : le prompt doit conserver l'interdiction de chiffre/unité, et la porte
   doit refuser « drei »/« üç » avant l'envoi ; sans ce test, un nombre écrit en toutes lettres passerait.
7. **Voix** : `de`/`tr` n'ont pas de voix ; l'ancien `reply_language` les aurait lus en français. Le test doit
   prouver `audio_b64 is None` et non une synthèse fr.

## Limite de clôture
Le « Done when » de #268 dit « sur le site Dalila ». Le site n'a que `fr`/`ar` (`web/i18n/routing.ts:4`) : la
preuve de bout en bout côté navigateur dépend de #32. Ce lot rend la partie Python complète et le mapping web
total ; #268 ne peut être fermé « sur le site » qu'après #32, sinon la preuve s'arrête à la route HTTP et aux
tests web.
