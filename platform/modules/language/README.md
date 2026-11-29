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
| `evaluate_detection(items, *, use_model, level)` | mesure d'auto-test de la détection sur des phrases étiquetées ; le rapport porte `policy` et `model_status_counts` |
| `compare_adoption_policies(items, *, level)` | toutes les politiques d'adoption sur les mêmes réponses du modèle (une consultation par phrase) |
| `select_adoption_policy(comparison)` | la règle de choix écrite en code (voir plus bas) |
| `health()` | état du module |

Huit langues : tunisien (`aeb`, écriture arabe ou arabizi), algérien (`arq`), libyen (`ayl`), arabe standard (`ar`),
français, anglais, allemand et turc. Chaque détection porte un attribut `script` (`Arab` ou `Latn`) ; le tunisien
en écriture latine s'étiquette `aeb-Latn` dans l'évaluation.

## Principe : le code d'abord, le modèle seulement en cas de doute

Les faits viennent du code, les choix d'un modèle de décision, les mots du modèle de langue.

- La détection est calculée par le code (indices lexicaux, écriture, parts de mots). Un modèle n'est consulté que
  si la confiance du code est basse. Sa réponse n'est jamais confiante : elle n'est adoptée que parmi les deux meilleurs
  candidats du code, jamais vers ni depuis `arq` ou `ayl` (politique `guarded`, voir « Politiques d'adoption du
  modèle »). Sinon le résultat du code est gardé et signalé (`model_status`, dont `not_trusted`). Ces constantes
  sont `to_confirm`.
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
sinon le statut est `busy`. Le budget est aussi l'échéance transmise à l'inférence (`deadline_s` = budget + 0,5 s,
`to_confirm`) : un appel abandonné est arrêté peu après et libère sa place. Le statut `timeout` est décidé par
horodatage : toute issue connue au budget ou après est `timeout`, jamais `unavailable` ni `used`. Limite : le premier
appel d'un processus construit le runtime d'inférence, avant le départ de l'échéance, et peut dépasser cette borne
(coût unique par processus).

**Taux de timeout visé : au plus 5 % des consultations de détection, à 3 s**, sur l'essai manuel avec un vrai modèle.
Mesuré le 2026-11-28, avant l'existence de l'échéance : 12 appels sur 52 au-delà du budget (23 %). Le chiffre de
0,7 s ne décrit pas cet appel : c'est une complétion d'un mot, alors que `decide` verbalisé demande un objet JSON de
jusqu'à 4 probabilités, avec une nouvelle connexion à chaque appel ; la moyenne mesurée était d'environ 2,2 s. Si le
taux reste au-dessus de 5 %, la correction est dans le coût de l'appel `decide` (réponse plus courte, connexions
réutilisées), pas dans une attente plus longue. Un timeout est sûr : le code répond, à confiance basse.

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

## Politiques d'adoption du modèle

Un modèle n'est consulté que si le code doute. Six politiques disent comment sa réponse est adoptée, après les
contrôles communs (choix invalide : `rejected` ; probabilité sous 0,5 : `rejected` ; désaccord avec une preuve forte :
`overruled` ; garde de la politique : `not_trusted`). Un refus garde la réponse du code et note `model_choice`.

| Politique | Règle |
| --- | --- |
| `record_only` | le choix est noté dans `model_choice`, jamais adopté |
| `unguarded` | règle d'origine, gardée comme référence mesurée |
| `keep_low` | adopté, confiance au plus 0,5 : une réponse du modèle n'est jamais confiante |
| `top_two` | adopté seulement parmi les deux meilleurs candidats du code (égalités incluses) |
| `no_arq_ayl` | jamais adopté quand le choix du modèle ou le premier du code est `arq` ou `ayl` |
| `guarded` | `top_two`, `no_arq_ayl` et `keep_low` ensemble : **le défaut** (`to_confirm`) |

Sous `guarded`, aucun résultat décidé par le modèle n'est confiant, et les scores `arq` et `ayl` sont ceux du code
seul. `no_arq_ayl` seul garde le nombre de réponses justes de `arq` et `ayl`, mais pas leurs erreurs confiantes.

**Règle de choix** (`select_adoption_policy`, testée, écrite avant l'essai réel). Une politique est retenue si (a) ses
erreurs confiantes ne dépassent pas celles du code seul et (b) pour chaque variété, ses réponses justes ne sont pas
inférieures à celles du code seul. Parmi elles, la plus grande somme de réponses justes l'emporte ; à égalité, celle
qui adopte le moins : `record_only`, `guarded`, `top_two`, `no_arq_ayl`, `keep_low`, `unguarded`. Sans aucun appel
`used`, la règle rend `record_only`.

Essai réel du 2026-11-28 (LunaRoute `glm-5.3-flash`, sans raisonnement, `decide` verbalisé, 180 phrases au niveau
`public`), seule politique existante alors, `unguarded` : aeb 7/14 devient 10/14 (2 erreurs confiantes), arq 12/14
devient 10/14, ayl 2/14 devient 1/14 (5 erreurs confiantes) ; 40 appels répondus, 12 au-delà du budget sur 52.

Tableaux figés avec les doublures (`tests/test_policy_comparison.py`, 180 phrases, **simulé** : ce ne sont pas des
mesures d'un modèle). Cellule : justes (erreurs confiantes). Code seul : aeb 11 (0), arq 14 (0), ayl 2 (0), ensemble
152 (0).

| Politique | Oracle aeb | arq | ayl | ensemble | Menteur aeb | arq | ayl | ensemble |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `record_only` | 11 (0) | 14 (0) | 2 (0) | 152 (0) | 11 (0) | 14 (0) | 2 (0) | 152 (0) |
| `guarded` | 20 (0) | 14 (0) | 2 (0) | 163 (0) | 10 (0) | 14 (0) | 2 (0) | 141 (0) |
| `top_two` | 20 (0) | 15 (0) | 14 (0) | 176 (0) | 10 (9) | 13 (1) | 2 (11) | 140 (28) |
| `no_arq_ayl` | 20 (0) | 14 (0) | 2 (0) | 163 (0) | 1 (9) | 14 (1) | 2 (11) | 114 (28) |
| `keep_low` | 21 (0) | 16 (0) | 16 (0) | 180 (0) | 1 (0) | 5 (0) | 0 (0) | 103 (0) |
| `unguarded` | 21 (0) | 16 (0) | 16 (0) | 180 (0) | 1 (9) | 5 (1) | 0 (11) | 103 (28) |

La règle choisit `keep_low` avec l'oracle et `record_only` avec le menteur. L'oracle choisit `keep_low` parce qu'un
modèle toujours juste doit être adopté partout ; ce n'est pas une preuve pour un vrai modèle. Le défaut reste
`guarded` : sur la seule mesure réelle, `keep_low` adopte les mêmes étiquettes que `unguarded`, qui ont fait perdre
`arq` et `ayl` (condition (b) non tenue), alors que `guarded` ne peut pas échouer sur (b) pour ces deux variétés ni
ajouter d'erreur confiante.

| Mesure | Résultat |
| --- | --- |
| `guarded`, vrai modèle | à mesurer (commande ci-dessous) |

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
- Relecture par un locuteur natif des phrases de dialecte : **toujours en attente**, donc tout chiffre dialectal est
  provisoire.
- Réduire le coût de l'appel `decide` (réponse plus courte, connexions réutilisées) si le taux de timeout dépasse 5 %.

## Essai avec un vrai modèle (manuel)

Jamais lancé par pytest ni par la CI. Il lit seulement les phrases synthétiques du module (niveau `public`), éteint le
cache d'inférence et n'affiche ni clé, ni phrase, ni texte brut du modèle. Il a besoin d'une base migrée, car un appel
externe écrit une trace d'égress et lit la clé de condensat des garde-fous :

```bash
cd platform
export DATABASE_URL=<une base migrée>
python -m kernel.migrations upgrade
python scripts/language_model_check.py --env-file <checkout>/.env --out /tmp/lang-run.jsonl
python scripts/language_model_check.py --env-file <checkout>/.env --budget-s 10   # répartition des latences au-delà de 3 s
```

`--env-file` ne charge que les clés `LUNAROUTE_*` ; `DATABASE_URL` vient toujours de l'environnement. `--set
adversarial` lance le jeu adverse. `--budget-s` doit être supérieur à 0 et au plus 599,5 (l'échéance envoyée, budget
plus 0,5 s, est plafonnée à 600 s). Codes de sortie : 0 mesure enregistrable ; 2 pas de clé ; 3 une réponse venait du
cache ; 4 garde-fous non prêts (la base n'est pas migrée ou injoignable) ; 5 le modèle n'a pas été mesuré (appel
`blocked` ou `unavailable`, ou aucun `used`). **Seule une exécution qui sort avec 0 s'enregistre ici**, avec le
tableau par politique, le taux de timeout face à 5 %, p50 et p95 et la politique choisie.

## Tests

`cd platform && pytest modules/language -rs`. Le test de câblage lance un sous-processus qui n'importe que
`modules.language.contract`, avec `INFERENCE_ALLOW_FAKE=true` et un registre temporaire ; il n'a besoin ni de
PostgreSQL ni de Redis.
