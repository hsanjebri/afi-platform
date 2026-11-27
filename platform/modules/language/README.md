# language

Détection de la langue et de l'écriture d'un texte, normalisation de l'arabe pour la recherche, conversion de
l'arabizi tunisien en écriture arabe, et réécriture d'une réponse dans la langue du visiteur. Le module ne possède
aucune table.

## Fonctions (`contract.py`)

| Fonction | Rôle |
| --- | --- |
| `detect(text, *, level, use_model)` | langue, écriture, confiance, chemin qui a décidé (`code`, `model`, `none`) et `model_status` |
| `normalize_arabic(text)` | retire les diacritiques et unifie les variantes de lettres, pour la recherche |
| `fact_tokens(text)` | formes canoniques des faits d'un texte (nombres, dates, identifiants, montants avec unité) |
| `arabizi_to_arabic(text, *, level, refine)` | convertit l'arabizi tunisien en écriture arabe sans toucher aux faits |
| `rewrite_reply(reply, language, script, ...)` | réécrit une réponse ; l'original est gardé sauf si tous les faits survivent |
| `evaluate_detection(items, *, use_model)` | mesure d'auto-test de la détection sur des phrases étiquetées |
| `health()` | état du module |

Huit langues : tunisien (`aeb`, écriture arabe ou arabizi), algérien (`arq`), libyen (`ayl`), arabe standard (`ar`),
français, anglais, allemand et turc. Chaque détection porte un attribut `script` (`Arab` ou `Latn`) ; le tunisien
en écriture latine s'étiquette `aeb-Latn` dans l'évaluation.

## Principe : le code d'abord, le modèle seulement en cas de doute

Les faits viennent du code, les choix d'un modèle de décision, les mots du modèle de langue.

- La détection est calculée par le code (indices lexicaux, écriture, parts de mots). Un modèle n'est consulté que
  si la confiance du code est basse. Sa réponse n'est adoptée que si elle passe les contrôles du module ; sinon
  le résultat du code est gardé et signalé (`model_status`).
- La conversion de l'arabizi est une table déterministe et prudente. Un affinage par modèle est facultatif
  (`refine=True`) et n'est accepté que si chaque fait garde exactement ses caractères.
- Une réécriture n'est acceptée que si le code trouve les mêmes faits avant et après, la bonne écriture, une
  longueur plausible. Sinon la réponse d'origine est renvoyée, avec la raison (`reason`).
- Le module ne lève jamais d'exception parce qu'un modèle est absent, lent ou refusé : il répond avec le code,
  en le signalant.

## Les trois tâches d'inférence

Déclarées dans `platform/modules/inference/registry.yaml`, atteintes uniquement par `modules.inference.contract` :

| Tâche | Opération | Usage |
| --- | --- | --- |
| `language.detect` | `decide` | choisir une langue quand le code doute |
| `language.rewrite_reply` | `generate` | réécrire une réponse |
| `language.arabizi_refine` | `generate` | affiner la conversion de l'arabizi |

Budgets d'attente : 3 s (détection), 10 s (affinage), 20 s (réécriture) ; au plus 8 appels de modèle en même temps,
sinon le statut est `busy`.

## Niveau de donnée

Le niveau fourni par l'appelant est transmis **tel quel** avec le texte du visiteur ou de la réponse. Sans niveau,
le texte compte comme confidentiel et seul un modèle local peut servir l'appel ; un texte `personal` est refusé par
toute habilitation (statut `blocked`, résultat du code). Le module ne baisse jamais un niveau et ne masque rien :
le masquage relève du câblage des garde-fous. Ses propres consignes sont de niveau `public`.

## Résultats mesurés (chemin du code seul, auto-test)

Mesure sur les 180 phrases étiquetées du module (`tests/data/labelled_sentences.jsonl`). C'est un **auto-test**, pas un
résultat de produit : les phrases et les listes de mots ont la même origine.

| Variété | Exactitude |
| --- | --- |
| français, anglais, allemand, turc | 1,00 |
| arabizi tunisien | 1,00 |
| arabe standard | 1,00 |
| algérien | 0,93 (13/14) |
| libyen | 0,64 (9/14) |
| tunisien en écriture arabe | 0,64 (9/14) |
| **ensemble** | **168 / 180** |

Zéro erreur confiante. Cible proposée pour le tunisien en écriture arabe : 0,80. **Cible NON ATTEINTE** (0,64).
Chaque erreur est une réponse à confiance basse, c'est-à-dire le cas où le modèle de décision est consulté.
Le chemin du modèle n'a été testé qu'avec des doublures et le fournisseur factice (`tests/test_inference_wiring.py`,
sous-processus, sans réseau), **jamais avec un vrai modèle**.

## Limites connues

- Les cibles et constantes marquées `to_confirm` (seuils de confiance, parts d'écriture, bornes de longueur) sont des
  propositions à confirmer.
- Les listes de mots et les phrases étiquetées pour l'algérien, le libyen et le tunisien ont été écrites sans lecteur
  natif : relecture nécessaire, le libyen en premier.
- Les mots partagés entre dialectes ou avec l'arabe standard ne sont volontairement pas des indices.
- La conversion déterministe de l'arabizi est prudente : seuls les mots tunisiens listés sont convertis. Un mot
  arabizi inconnu reste en latin et compte comme un identifiant ; le réécrire en écriture arabe est donc refusé.
- Un nombre écrit avec un séparateur ambigu est gardé exactement tel quel.
- Une réécriture est refusée dès qu'un nombre, une date, un identifiant, un montant ou son unité diffère ; la réponse
  d'origine est alors renvoyée. Les montants et dates écrits en lettres, et le sens (une négation perdue), ne sont pas
  contrôlés.

## Suites

- Brancher `evaluate_detection` à la commande d'évaluation (`python -m app.evaluation`).
- Un essai avec un vrai modèle.
- Relecture par un locuteur natif.

## Tests

`cd platform && pytest modules/language -rs`. Le test de câblage lance un sous-processus qui n'importe que
`modules.language.contract`, avec `INFERENCE_ALLOW_FAKE=true` et un registre temporaire ; il n'a besoin ni de
PostgreSQL ni de Redis.
