# guards : protection des données avant tout appel de modèle

Le module `guards` est la frontière de confidentialité de la plateforme. Il ne produit aucun texte, ne
décide aucune attribution et n'appelle aucun modèle : c'est du code déterministe (bibliothèque standard
Python, aucune dépendance ajoutée).

> La détection est une seconde ligne, au mieux : c'est la barrière de niveau, et non le scanner, qui empêche
> une donnée confidentielle d'atteindre un modèle externe.

## Ce que fait le module

- Il attribue un niveau de donnée (`public`, `internal`, `confidential`, `personal`) par règle, à l'entrée,
  à partir du type de document ou du champ. Un type, un enregistrement ou un champ inconnu est
  `confidential`; une liste de champs vide aussi. Ce sont des tables de `levels.py`, relues comme du code :
  l'appelant ne choisit pas le niveau d'une donnée, il le demande.
- Il retire les données personnelles (noms, téléphones, CIN, RNE, courriels) d'un texte.
- Il remplace les noms de soumissionnaires, de personnes, les références et les montants par des
  marqueurs stables (`[BIDDER_A]`, `[PERSON_B]`, `[AMOUNT_C]`, `[REF_D]`) et garde la correspondance.
- Il enveloppe les documents comme des données, jamais comme des instructions.
- Il scanne tout texte sortant et refuse si le niveau dépasse l'habilitation du modèle.
- Il tient le journal des sorties (egress) : une empreinte HMAC-SHA-256 par envoi, jamais le texte.

## Fonctions du contrat (`modules.guards.contract`)

| Fonction | Rôle |
| --- | --- |
| `label_document`, `label_field`, `label_fields` | niveau par règle; inconnu = `confidential` |
| `known_fields(record_type)` | champs au niveau explicite d'un type d'enregistrement (vide si le type est inconnu) |
| `redact_personal_data(text, known_names)` | remplace les données personnelles par `[CIN]`, `[RNE]`, `[PHONE]`, `[EMAIL]`, `[NAME]` |
| `pseudonymise(request)` | marqueurs stables par portée (`scope`); renvoie `mapping_id` et `issue_id` |
| `restore(text, issued)` | remet les formes écrites remplacées par CET appel, et seulement ses marqueurs |
| `wrap_untrusted(text, source)` | enveloppe de données non fiables, avec un nonce frais par appel |
| `scan_outbound(request)` | décide si le texte peut partir vers un modèle d'une habilitation donnée |
| `payload_digest(text)` | seul moyen de calculer l'empreinte du journal (HMAC-SHA-256, clé gardée par guards) |
| `record_egress(record)` / `list_egress(since, limit)` | ajoute / lit le journal des sorties, du plus récent au plus ancien |
| `health()` | `ok` si la base répond et que la clé existe, sinon `down`; ne lève jamais |

Aucune fonction ne renvoie la correspondance, la liste des entrées ni la clé. Aucune route, commande ou
événement n'expose guards.

## Ordre que l'appelant doit suivre (enregistrer avant d'envoyer)

1. `redact_personal_data`
2. `pseudonymise`
3. `wrap_untrusted` (pour les documents)
4. `scan_outbound` avec le niveau déclaré (issu de `label_*`; `None` compte comme confidentiel)
5. `payload_digest`, puis `record_egress(blocked=not allowed)`
6. envoyer seulement si `allowed` est vrai et que `record_egress` a rendu la main

Si l'enregistrement échoue, rien n'est envoyé. Guards documente cet ordre et teste son côté
(`test_documented_order_sends_nothing_when_recording_fails`); **le faire respecter dans chaque appelant
est un travail distinct** (branchement dans le module `inference`), non fait ici.

## Ce qu'est un refus

- `scan_outbound` ne lève jamais pour une requête valide : tout échec est `allowed=False` avec un code
  (`level_above_clearance`, `personal_data_found`, `input_too_large`, `known_values_over_limit`,
  `input_too_complex`, `scanner_error`). Tout refus est au moins `confidential`.
- Toute autre fonction rend son résultat ou lève une sous-classe de `GuardsError` : `GuardsUnavailable`
  (base injoignable, non migrée, délai dépassé, pool épuisé, clé absente), `MappingNotFound`,
  `GuardsRefused` (entrée trop grande ou trop complexe, métadonnées refusées, échec interne).
- L'appelant traite `allowed=False` et toute `GuardsError` comme « rien ne part ». Une erreur porte un
  code fixe, sans texte, sans cause chaînée (`__cause__` et `__context__` sont `None`).

## Où vivent la correspondance et la clé

Schéma PostgreSQL `guards` : les formes écrites d'origine seulement dans `pseudonym_issue_entries.original`,
les clés de marqueur seulement dans `pseudonym_entries.value_key`, la portée dans
`pseudonym_scopes.scope`, la clé HMAC dans `digest_key` (générée dans la base à la migration, jamais dans
le dépôt). Le journal `egress_log` n'a aucune colonne de texte et refuse `UPDATE`, `DELETE` et `TRUNCATE`.

Ni journal, ni message d'erreur, ni `repr` ne contient un texte, une valeur connue, une forme d'origine, une
portée ou la clé. Le moteur de guards ne journalise jamais ni paramètres liés (`hide_parameters`) ni lignes de
résultat : son logger (`sqlalchemy.engine.Engine.guards`) porte un filtre qui écarte tout enregistrement
sous INFO, quel que soit le niveau réglé par l'opérateur.

## Les nombres ne sont jamais modifiés

La clé d'un montant ou d'une référence est son texte exact, avec deux normalisations seulement : chiffres
ramenés en ASCII, espaces consécutifs ramenés à un. Les séparateurs sont gardés : `0.007 DT` et `0007 DT`
reçoivent deux marqueurs, comme `1000,5 DT` et `10005 DT`. `restore` rend la forme écrite d'origine, octet
pour octet. Les noms, eux, sont comparés sur un squelette (lettres et chiffres, casse, accents, voyelles
arabes et lettres d'apparence voisine repliés).

Les détections qui se chevauchent ou se touchent sont fusionnées en leur union, sous le type le plus strict
(`cin`, `rne`, `phone`, `email`, `person_name`, `confidential_document_id`, `bidder_name`, `amount`). La
rédaction rescanne sa propre sortie, au plus 3 passes, et refuse (`GuardsRefused`) s'il reste une
donnée personnelle.

## Détection (formats à confirmer avec AFI : `to_confirm`)

Les formats d'identifiants ci-dessous sont des **hypothèses** à confirmer avec AFI. On sur-détecte
d'abord. Les chiffres sont lus quel que soit le système (ASCII, arabo-indiens, pleine chasse) et malgré
espaces, tirets, points, barres et caractères invisibles.

| Type | Règle (`to_confirm`) |
| --- | --- |
| `phone` | suite précédée de `+` ou commençant par `00`, de 10 à 15 chiffres; 11 chiffres commençant par `216`; 8 chiffres commençant par 2 à 9 écrits en groupes 2-3-3 |
| `cin` | toute autre suite de 8 chiffres ou plus (9 à 24 chiffres : « de type pièce d'identité ») |
| `rne` | 7 chiffres suivis d'une lettre, éventuellement `/X/X/000` |
| `email` | autour de chaque `@` (ou `[at]`, `(at)`, `{at}`), partie locale 64 caractères au plus, domaine avec un point |
| `amount` | devise (`dt`, `tnd`, `dinar(s)`, `millime(s)`, `md`, `mdt`, `kdt`, `د.ت`, `دينار`, `دنانير`, `مليم`, `مليون`) avec une suite de chiffres juste avant, ou `tnd`/`dt` juste avant la suite |
| `person_name` | 1 à 3 mots latins en majuscule initiale (ou 1 à 2 mots arabes) après une civilité (`M.`, `Mme`, `Mlle`, `Dr`, `السيد`, `الدكتور`, ...); plus tout nom connu |
| valeurs connues | squelette de la valeur trouvé dans le squelette du texte, aux frontières de mots (ou après `و ف ب ك ل`, `ال`) |

Les groupes de chiffres d'un même nombre sont séparés par au plus 16 caractères écrits (invisibles compris), dont au plus une ligne
vide et trois espaces ou tabulations de chaque côté d'un saut de ligne : une constatation `phone` ou `cin` ne s'étend donc pas sur un espace démesuré.

### Téléphone écrit dans une liste de nombres

Les mêmes formes `phone` sont reconnues sur des **fenêtres** de groupes de chiffres consécutifs d'une liste
séparée par une virgule, un point-virgule, une barre verticale ou une virgule arabe (`،`), avec le même
écart que les groupes d'un nombre (16 caractères au plus en tout, au plus une ligne vide, trois espaces ou
tabulations au plus de chaque côté d'un saut de ligne). Une fenêtre est un
téléphone exactement quand les mêmes groupes écrits séparés par une seule espace en sont un pour la règle
ci-dessus (`12, 25, 555, 777` donne `[PHONE]` sur `25, 555, 777`, comme `25 555 777`). Une fenêtre fait au
plus 128 caractères et 15 chiffres, elle ne contient aucun groupe rattaché à un montant, une date ou un
numéro de texte juridique, et elle couvre au moins deux éléments de la liste. Ambiguïté acceptée : `25, 120,
300` (2, 3 et 3 chiffres) est un téléphone, comme `25 120 300`; de même une ligne de zéros (`0, 0, 0, ...`
de 10 chiffres ou plus), forme déjà détectée écrite avec des espaces.

Les détecteurs sont ancrés sur un déclencheur et n'examinent que 320 caractères autour : pas d'expression
régulière non bornée sur le texte entier. Au-delà de 200 000 caractères, de 500 valeurs connues, ou de
20 000 candidats de correspondance, on refuse.

### Deux exemptions de détection (acceptées, résiduelles)

1. **Dates et plages de dates calendaires** : une suite écrite exactement comme une date valide
   (`AAAA-MM-JJ`, `AAAA/MM/JJ`, `JJ/MM/AAAA`, `JJ-MM-AAAA`, `JJ.MM.AAAA`, même séparateur, année 1900 à 2099) n'est pas
   un identifiant. Risque résiduel : un identifiant qui s'écrit comme une date valide n'est pas détecté.
2. **Numéros de texte juridique** : `AAAA-N` à `AAAA-NNNN` (année 1900 à 2099) placé juste après un mot clé
   juridique (`décret`, `loi`, `arrêté`, `circulaire`, `أمر`, `قانون`, `قرار`, `منشور`) n'est pas un
   identifiant. Risque résiduel : un identifiant de cette forme, après un tel mot, n'est pas détecté.

## Borne de temps de la base

`SqlStore` a son propre moteur (jamais le moteur partagé) : pool de 5, sans débordement, attente de pool
2 s, connexion 2 s, `statement_timeout` et `lock_timeout` de 2 s (en session et par transaction),
`idle_in_transaction_session_timeout` 10 s, keepalives TCP. Chaque méthode exécute au plus six requêtes
après les deux `SET LOCAL`. Borne vraie par appel : 2 s de pool + 2 × 2 s (vérification et une reconnexion)
+ 6 × 2 s = **18 s**, après quoi `GuardsUnavailable` est levée. **Le cas d'une partition réseau en plein
milieu d'une requête repose sur les keepalives TCP (environ 4 s) et n'est pas testé.**

## Limites connues

- Non détecté (la barrière de niveau est la défense) : identifiant écrit comme une date valide ou comme un
  numéro de texte après un mot clé juridique; lettres substituées à des chiffres dans un identifiant (`O`
  pour `0`); nom de personne ni connu ni précédé d'une civilité; valeur connue de squelette inférieur à
  2 caractères; courriel écrit avec des mots au lieu de `@`.
- Table de sosies fermée : seules les lettres cyrilliques et grecques de `CONFUSABLES` (dans `text.py`) sont
  ramenées à une lettre latine; une lettre hors de cette table (par exemple arménienne) n'est pas repliée,
  donc une valeur connue écrite avec elle n'est pas reconnue. La barrière de niveau décide.
- Un courriel écrit avec des espaces autour de `[at]` (`nom [ at ] example.invalid`) n'est pas détecté; seules
  les formes collées `[at]`, `(at)`, `{at}` le sont. La barrière de niveau décide.
- Montants : une virgule suivie d'une espace sépare les éléments d'une liste (`1, 2, 3 DT` ne couvre que
  `3 DT`); une virgule collée aux chiffres est un séparateur de groupes ou de décimales.
- Les formats d'identifiants sont des hypothèses, à confirmer avec AFI; le rappel réel sur ses données n'est
  pas mesuré.
- Une même passe qui remplace deux écritures d'un même nombre (chiffres arabo-indiens et ASCII) leur donne
  un seul marqueur; `restore` rend la première forme écrite de l'appel.
- Un autre moteur SQLAlchemy ou une trace au niveau du pilote activée par un opérateur échappe au contrôle
  du module.
- L'application de l'ordre ci-dessus dans chaque appelant n'est pas faite ici.
