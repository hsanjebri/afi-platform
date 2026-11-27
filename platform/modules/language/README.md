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

Mesure sur les 180 phrases étiquetées du module (`tests/data/labelled_sentences.jsonl`, jamais modifiées). C'est un
**auto-test**, pas un résultat de produit : les phrases et les listes de mots ont la même origine.

| Variété | Exactitude (phrases simples) |
| --- | --- |
| français, anglais, allemand, turc | 1,00 |
| arabizi tunisien | 1,00 |
| arabe standard | 1,00 |
| algérien | 0,86 (12/14) |
| libyen | 0,14 (2/14) |
| tunisien en écriture arabe | 0,50 (7/14) |
| **ensemble (180 phrases)** | **152 / 180** |

Zéro erreur confiante. Avant le durcissement des indices (voir ci-dessous) : algérien 0,93 (13/14), libyen 0,64 (9/14),
tunisien en écriture arabe 0,64 (9/14), ensemble 168 / 180. La baisse vient de deux choix : le dialecte n'écarte plus
la langue standard que sur preuve forte, et les mots qui sont aussi de l'arabe standard ne sont plus des indices.
Aucun mot n'a été ajouté pour regagner de l'exactitude.

Cibles proposées **NON ATTEINTES** : tunisien en écriture arabe 0,80 (mesuré 0,50), libyen 0,60 (mesuré 0,14), et le
groupe « arabizi dans une phrase française » (cible 0,70, mesuré 6/9). Chaque erreur est une réponse à confiance
basse, c'est-à-dire le cas où le modèle de décision est consulté. Le test garde un plancher de non-régression (0,45
et 0,10 ; 0,60 pour le groupe), qui n'est pas une cible.
Le chemin du modèle n'a été testé qu'avec des doublures et le fournisseur factice (`tests/test_inference_wiring.py`,
sous-processus, sans réseau), **jamais avec un vrai modèle**.

### Jeu adverse

`tests/data/adversarial_sentences.jsonl` : 33 phrases (12 issues d'un audit, 21 écrites par l'implémenteur) où des
noms propres ou des mots d'arabe standard ressemblent à des indices de dialecte (`Ena`, `Hna`, `Saha`, `Barra`,
`ماشي`, `قاع`, `نبي`…) dans des phrases françaises, anglaises, allemandes, turques ou en arabe standard. Le test exige
**aucune réponse confiante fausse** (une réponse à confiance basse est acceptable). Avant correction : **16 réponses
confiantes fausses sur 33** (les 12 de l'audit et 4 des nôtres). Après : **0**.

Règles qui en découlent : le dialecte n'écarte la langue standard que s'il a au moins un indice de poids 2 ou un mot
arabizi à chiffre, **et** un score cumulé d'au moins 3 ; un résultat dialectal dont tous les indices sont de poids 1
est plafonné à la confiance « mixte » (0,5), dans les deux écritures. Les mots d'arabe standard ordinaire sont retirés
des listes (`ماشي` marchant, `قاع` fond, `نبي` prophète, `شن` il a lancé, `زي` tenue, `كاين` être, `اني` « certes je »,
`بكره` matin, `زين` parure, `عليا` supérieure, `فمه` sa bouche, `مالا` argent, `نحب` nous aimons, `تنجم` il résulte,
`بربي` « par mon Seigneur ») ; en écriture latine, `kifah`, `behi` et `fama` (prénoms) passent au poids 1, comme
`ena`, `hna`, `saha`, `elli`, `el`, `ahla`, `barra`, `wallah`.

## Limites connues

- Les cibles et constantes marquées `to_confirm` (seuils de confiance, parts d'écriture, bornes de longueur) sont des
  propositions à confirmer.
- Les listes de mots et les phrases étiquetées pour l'algérien, le libyen et le tunisien ont été écrites sans lecteur
  natif : relecture nécessaire, le libyen en premier.
- Les mots partagés entre dialectes ou avec l'arabe standard ne sont volontairement pas des indices.
- La conversion déterministe de l'arabizi est prudente : seuls les mots tunisiens listés sont convertis. Un mot
  arabizi inconnu reste en latin et compte comme un identifiant ; le réécrire en écriture arabe est donc refusé.
- Un nombre écrit avec un séparateur ambigu est gardé exactement tel quel.
- Une réécriture est refusée dès qu'un nombre, une date, un identifiant, une URL, une adresse e-mail, un pseudo ou
  mot-dièse, un montant ou son unité diffère ; la réponse d'origine est alors renvoyée. Les montants et dates écrits
  en lettres, et le sens (une négation perdue), ne sont pas contrôlés.
- **Les nombres sont comparés dans l'ordre** (nombres, montants avec unité, dates) ; les identifiants, URL et e-mails
  sont comparés comme un ensemble. Conséquence connue : une réécriture fidèle qui inverse l'ordre de deux nombres
  est refusée et la réponse d'origine est renvoyée (échec sûr).
- Un séparateur reformaté à valeur égale (`12,50 TND` devenu `12.50 TND`) reste accepté ; un séparateur ambigu
  (`1.500`) doit rester tel quel.
- Dates écrites avec un nom de mois : un seul fait, valeur `année-mois-jour` (`27 novembre 2026` = `27 November 2026`
  = `٢٧ نوفمبر ٢٠٢٦`). Tables : français, anglais, allemand, turc, arabe standard (`يناير`… `ديسمبر`) et noms
  maghrébins (`جانفي فيفري مارس أفريل ماي جوان جويلية أوت سبتمبر أكتوبر نوفمبر ديسمبر`). Un nom de mois sans jour ni
  année voisins n'est pas un fait. Non couverts : suffixes ordinaux (`1er`, `27th`), noms levantins (`كانون الثاني`).
- Une URL est reconnue où qu'elle commence (après `:`, `(`, `[` ou un guillemet, schéma en majuscules, `www.` sans
  schéma). Un nom de domaine nu (`label.label`) est protégé s'il se termine par un suffixe connu : `tn`, `com`, `org`,
  `net`, `fr`, `gov` (donc `gov.tn`), `edu`, `info`, `int`, `io`, `eu`, `dz`, `ly`, `ma`. Un autre suffixe n'est pas
  reconnu.

## Suites

- Brancher `evaluate_detection` à la commande d'évaluation (`python -m app.evaluation`).
- Un essai avec un vrai modèle.
- Relecture par un locuteur natif.

## Tests

`cd platform && pytest modules/language -rs`. Le test de câblage lance un sous-processus qui n'importe que
`modules.language.contract`, avec `INFERENCE_ALLOW_FAKE=true` et un registre temporaire ; il n'a besoin ni de
PostgreSQL ni de Redis.
