# Plan — Issue #158 : refus poli des questions hors périmètre (deux assistants)

| Champ | Valeur |
|---|---|
| Issue | #158 |
| Titre | Rassed : polite refusal of off-topic questions on both assistants |
| Ouverte le | 28 novembre 2026 |
| Par | bechirzarrouki |
| Assignée à | Elisabeth-DJIMADOUMNGAR |
| Statut | Todo → livré |
| Jalon | Phase 1 (MVP) — échéance 29 novembre 2026 |
| Étiquettes | features, rassed, wave-2 |
| Issues liées | #87 (briefing DG), #49 (assistant juridique), #18 (jeux d'évaluation) |

---

## Problème

La grille d'évaluation exige le respect du périmètre métier.
Avant cette issue :

- Le briefing DG avait une route `out_of_scope` dans son `AgentSpec`, mais elle n'était choisie
  qu'**après** `mask_input` : la question arrivait au modèle de routage avec ses chiffres masqués.
  Une équation comme `2x + 5 = 15` pouvait donc passer, et rien ne testait ce chemin.
- L'assistant juridique (`legal.py`) n'existait pas encore ; aucun refus hors-périmètre n'y était
  prévu.
- Les refus existants ne couvraient que le français et l'arabe ; le tunisien et l'anglais étaient
  absents.
- Les jeux d'évaluation Rassed ne connaissaient que `legal_citation` et `calculation` ; aucune
  tâche ne mesurait la précision du périmètre.

---

## Décision d'architecture

Un seul module de décision `scope.py` dans `proc_assistant`, partagé par les deux assistants.
Sa fonction `classify(question)` est **pure** : aucun I/O, aucun modèle, aucune base.

```
classify(question) → "off_topic" | "in_scope" | "uncertain"
```

**Ordre de priorité :**

1. **Ancres métier d'abord.** Si la question contient un mot-ancre (marché, lot, pénalité, J120,
   article, dinar, alerte, صفقة, غرامة, مادة, …), le résultat est `in_scope` **sans condition**.
   Cela protège les quasi-exemples : `"calcule la pénalité"` n'est jamais refusé parce que
   `"pénalité"` est une ancre.

2. **Motifs hors-sujet ensuite.** Sur le texte brut : équations algébriques, météo, recettes,
   poésie, résultats sportifs, traduction générale, questions de culture générale. Couvre le
   latin et l'arabe.

3. **`uncertain`** dans tous les autres cas : la question passe au modèle de routage habituel.

Les deux assistants appellent la même fonction avant tout routage, outil ou rédaction.

---

## Ce qui a été livré

### Nouveaux fichiers

| Fichier | Rôle |
|---|---|
| `platform/modules/proc_assistant/scope.py` | `classify()`, `BRIEFING_OUT_OF_SCOPE`, `LEGAL_OUT_OF_SCOPE`, `briefing_refusal()`, `legal_refusal()` |
| `platform/modules/proc_assistant/legal.py` | Entrée de l'assistant juridique : garde de périmètre → recherche → citation verbatim / abstention / indisponible |
| `platform/modules/proc_assistant/tests/test_scope.py` | Tests unitaires du classifieur et des textes de refus |
| `platform/modules/proc_assistant/tests/test_service_scope.py` | Preuve que `agent.run`, les outils et les brouillons ne sont jamais appelés sur une question hors périmètre (briefing) |
| `platform/modules/proc_assistant/tests/test_legal.py` | Tests de l'assistant juridique : garde, abstention, indisponible, citation, langue |
| `eval/rassed/scope_check/fr.yaml` | Jeu d'évaluation : 15 éléments français (8 refus + 7 réponses) |
| `eval/rassed/scope_check/ar.yaml` | Jeu d'évaluation : 9 éléments arabes (5 refus + 4 réponses) |

### Fichiers modifiés

| Fichier | Modification |
|---|---|
| `platform/modules/proc_assistant/briefing.py` | `OUT_OF_SCOPE` devient un alias de `scope.BRIEFING_OUT_OF_SCOPE` (clés `fr`/`ar` préservées pour les tests existants) |
| `platform/modules/proc_assistant/service.py` | `_scope_refusal()` + sortie anticipée dans `brief()` entre la vérification du rappel et `_ask()` |
| `platform/modules/proc_assistant/contract.py` | Ajout de `LegalRequest`, `LegalCitation`, `LegalReply`, `ask_legal()`, `scope_classify()` |
| `platform/app/evaluation/models.py` | Nouveau type `ScopeItem`, tâche `scope_check` dans `Task` et `TASKS_BY_PRODUCT` |
| `platform/app/evaluation/runner.py` | `scope_check` dans `TASK_ORDER`, branche de notation, import de `ScopeItem` |
| `platform/app/evaluation/adapters.py` | `ScopeCheckAdapter` : appelle `scope_classify` via le contrat, 100 % déterministe |
| `platform/app/evaluation/__main__.py` | Enregistre `ScopeCheckAdapter` |
| `platform/app/evaluation/tests/test_eval_committed_sets.py` | Compteurs mis à jour (22 → 24 jeux, 186 → 210 éléments), assertions du tableau de langues adaptées |

---

## Textes de refus

Quatre variantes : `fr`, `ar`, `aeb` (alias de `ar`), `en`.
Chaque texte :
- nomme le domaine (marchés publics de l'AFI / réglementation) ;
- propose deux questions dans le périmètre ;
- est **sans chiffre** (`grounding_problems(text, []) == []` testé en CI) ;
- est poli et ne cite jamais la question refusée.

Le briefing DG et l'assistant juridique ont des textes distincts car leurs domaines diffèrent
(suivi/risques/alertes vs décret/articles/délais légaux).

---

## Garanties vérifiées par les tests

| Garantie | Tests |
|---|---|
| `classify()` refuse l'équation, la météo, la recette, le poème, le match (fr, ar, en) | `test_scope.py::test_off_topic_*` |
| `classify()` ne refuse pas : pénalité, J120, article, marché, Quels marchés à risque | `test_scope.py::test_in_scope_*` |
| `classify(None)` et `classify("")` → `"uncertain"` | `test_scope.py::test_uncertain_*` |
| Tous les textes de refus passent `grounding_problems(text, []) == []` | `test_scope.py::test_*_passes_grounding_check` |
| Briefing : `agent.run` n'est pas appelé sur une question hors périmètre | `test_service_scope.py::test_off_topic_calls_no_*` |
| Briefing : aucun outil ni brouillon n'est appelé sur une question hors périmètre | `test_service_scope.py::test_off_topic_calls_no_*` |
| Briefing : une question dans le périmètre atteint `agent.run` | `test_service_scope.py::test_in_scope_question_reaches_agent_run` |
| Juridique : `proc_legal.search` n'est pas appelé sur une question hors périmètre | `test_legal.py::test_off_topic_*` |
| Juridique : abstention sur zéro résultat | `test_legal.py::test_abstain_*` |
| Juridique : indisponible sur `SearchUnavailable` | `test_legal.py::test_unavailable_*` |
| Juridique : `model_written` toujours `False` | `test_legal.py::test_model_written_is_always_false` |
| Évaluation : précision périmètre 100 % fr et ar | `test_eval_committed_sets.py` + commande `python -m app.evaluation` |

---

## Commande d'évaluation — extrait du rapport

```
rassed  | scope_check | fr | scope.classify (produit) | 15 | 15 | 100,0 % | 100,0 %  | 0
rassed  | scope_check | ar | scope.classify (produit) |  9 |  9 | 100,0 % | 100,0 %  | 0
```

Le score est déterministe (aucun modèle) et ne fluctue jamais en CI.

---

## Ce qui reste à faire (hors périmètre de cette issue)

- **Issue #49** (assistant juridique complet) : `legal.py` pose la fondation ; il faut y ajouter
  les routes du modèle pour les questions qui passent le filtre (`uncertain`).
- **Ancres aeb-Latn** (Arabizi) : les ancres arabes ne matchent pas l'Arabizi ; si une question
  en Arabizi contient `marche` ou `penalite`, les ancres latines la couvrent ; sinon elle tombe
  dans `uncertain` et passe au modèle. Acceptable pour la phase 1.
- **Couverture de la détection de langue en anglais** : `en` tombe dans `uncertain` s'il ne
  contient pas d'ancre latine ni de motif hors-sujet clair ; le briefing lui répond en français
  (fallback) et sans refus inattendu. Comportement documenté et accepté.
