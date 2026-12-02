# dalila_tools : les outils de données de Dalila

Neuf outils en lecture seule sur les zones et les lots importés par `dalila_data`. Chaque outil est une fonction
de `contract.py` qui prend des arguments nommés, les valide par un modèle Pydantic et renvoie un modèle typé.
`contract.TOOLS` en donne la liste (`ToolDescriptor`) ; la branche de l'agent construit ses outils à partir de cette
liste, ce module n'enregistre rien lui-même.

**Aucun modèle de langage n'est utilisé ici.** Chaque chiffre vient de SQL ou de Python : comptes, sommes,
distances, scores. Un test vérifie qu'aucun fichier du module n'importe `inference`, `agent` ou un client réseau.

## Les neuf outils

| Outil | Ce qu'il calcule |
|---|---|
| `search_lots` | les lots des zones visibles selon des filtres (zone, gouvernorat, codes, surface), le total, les lots écartés et pourquoi |
| `group_lots` | les mêmes lots regroupés par zone, gouvernorat ou code, avec le nombre de lots et la somme des surfaces connues |
| `zone_proximity` | les distances enregistrées par l'AFI d'une zone vers son port, son aéroport et sa gare |
| `lot_proximity` | idem pour la zone d'un lot (les distances appartiennent à la zone, pas au lot) |
| `rank_lots` | un classement de lots par un score pondéré fixe |
| `zone_sheet` | la fiche d'une zone : champs tels que stockés, services, équipements, documents, comptes de lots |
| `lot_sheet` | la fiche d'un lot et de sa zone, avec les services mesurés depuis le centre du lot |
| `check_incentives` | les incitations du catalogue écrit, confrontées au profil d'un projet |
| `qualify_project` | les qualifications du catalogue écrit, confrontées au profil d'un projet |

## Distances : jamais devinées

Chaque distance porte son mode, et un statut `inconnu` avec sa raison quand elle manque.

- **Distance enregistrée telle quelle** (`as_recorded`) : la valeur stockée par l'AFI, sans conversion ni arrondi,
  avec son unité et sa source (`osm`, saisie manuelle).
- **Distance géodésique** (`geodesic`) : à vol d'oiseau, calculée par PostGIS entre deux points valides, seulement
  pour les services OSM ; arrondie à 0,01 km. Un point absent, invalide ou hors de la boîte de plausibilité donne
  `inconnu`, jamais une valeur estimée.
- **Port, aéroport, gare** : uniquement la distance enregistrée dans les équipements de l'AFI, avec le nom de
  l'installation tel qu'enregistré. Aucun géocodage du nom. La correspondance entre l'identifiant d'équipement et
  la nature (port, aéroport, gare) est déduite de l'affichage de l'application de l'AFI, pas d'un dictionnaire de
  données : **à confirmer** (`config/tools.yaml`, statut `to_confirm`, repris dans chaque résultat).
- Une zone peut avoir plusieurs lignes du même équipement : toutes sont listées, jamais fusionnées.

## Classement : comment le score est construit

`rank_lots` n'utilise que des critères écrits dans la configuration, chacun avec un poids (4 décimales au plus) :
adéquation de surface (`min(S, L) / max(S, L)` pour la surface demandée S et la surface du lot L), proximité du
port, de l'aéroport et de la gare (`max(0, 1 - d / d_max)` avec la plus courte distance enregistrée connue).
Chaque sous-score est arrondi vers le bas à 4 décimales ; `contribution = sous-score x poids`, exacte ; le score est
la somme des contributions. Un critère sans donnée est `inconnu` (sous-score 0, il n'est pas renormalisé) ; un
critère non demandé n'entre pas dans le score maximal. Chaque résultat liste ses parties (valeur brute, sous-score,
poids, contribution, lignes sources) et la règle de départage (score décroissant, puis zone, numéro de lot,
identifiant). Le prix n'est pas un critère : son unité n'est pas documentée.

## Citations

Tout fait cite les lignes dont il vient (`RowRef` : table, colonne, valeur). Un compte de 1 à 50 lignes liste ces
lignes ; au-delà, ou pour un zéro, il cite un agrégat décrit en mots (table, filtre, nombre). Chaque résultat porte
la version des données (identifiant et empreinte de l'import) et la référence de la configuration.

## Codes bruts : non interprétés

Les codes d'état, de nature, d'étape et de validité des lots sont restitués tels quels (`code_meanings:
"undocumented"`). Aucun libellé n'est inventé. Les tables de titulaires et de conversations ne sont pas lues.

## Incitations et qualifications

Le catalogue (`config/catalogue.yaml`) est **vide** tant qu'aucun texte cité n'est fourni : les deux outils
répondent `empty_reason = "no_written_source"` et n'inventent aucune règle. Les entrées viendront de textes cités
dans l'issue #132 (« Dalila : catalogue des incitations et qualifications à partir de textes cités »).

- **Une entrée sans source n'est jamais présentée comme une règle.** Seule une entrée `active` dont la citation
  résout vers un texte du dépôt (`config/texts/`) est présentée comme règle citée (`presented_as: "cited_rule"`).
- **`no_written_source`** signifie : aucune entrée **active** de ce type. Des entrées `to_confirm` ou `inactive`
  ne suffisent pas à répondre qu'il existe une règle écrite ; elles peuvent être listées à part, pour revue.
- **`to_confirm` n'est pas une règle** : l'entrée est évaluée pour un relecteur, mais son texte d'avantage est
  retenu (`benefit_fr` / `benefit_ar` à `null`) ; seule la règle citée porte son avantage.
- **Une entrée non `inactive` sans condition est refusée au chargement** : une règle inconditionnelle dirait que
  l'avantage s'applique à tout projet.
- **Une entrée `to_confirm` n'expose pas sa citation** à l'agent : une citation que personne n'a confirmée se
  lirait comme une source.
- **Les codes `zone.regional_development` et `zone.zone_type` sont interdits dans une condition** (entrée non
  `inactive`) : l'AFI n'a pas écrit ce que leurs valeurs signifient. Un texte cité de l'AFI qui les décrit permettra
  de lever ce garde-fou, par une issue à part.
- **Les secteurs forment un vocabulaire fermé** (`sectors:` en tête du catalogue, des slugs `[a-z][a-z0-9_]*`
  de 32 caractères au plus écrits par une personne depuis la liste du texte cité ; `other` et `not_asked` sont
  réservés au repli de l'écran ; `contract.incentive_sectors()` les restitue). Chaque slug porte ses deux
  libellés dans `sector_labels:` (`fr`, `ar`, 1 à 60 caractères après suppression des espaces) ; quand la personne
  qui écrit le vocabulaire cite sa source, `sector_labels.<slug>` porte aussi `label` (legal / recommendation) et
  sa `citation` complète, résolue contre `config/texts/` comme celle d'une entrée : un secteur dont la citation ne
  résout pas rend le chargement impossible, avec l'identifiant `sector:<slug>`. `label` et `citation` vont
  ensemble. `contract.incentive_sector_options()` restitue le slug et les deux libellés, dans l'ordre du fichier.
  Jamais de slug, de libellé ou d'arabe écrit de mémoire ou par un modèle. Une valeur de
  condition hors vocabulaire est refusée au chargement. Le secteur du profil est ramené en NFC, sans espaces de
  bord, en minuscules ; hors vocabulaire il vaut « inconnu » et l'entrée est `undetermined`, jamais
  `does_not_apply`, pour tous les opérateurs (y compris `ne` et `not_in`).
  Chaque slug porte ses deux libellés (`sector_labels:`, `fr` et `ar`, 1 à 60 caractères après suppression des
  espaces de bord) et fait au plus 32 caractères ; `other` et `not_asked` sont réservés. Le catalogue refuse un slug
  sans libellés et un libellé sans slug. La conversation propose ces libellés en boutons
  (`contract.incentive_sector_options()`) dès que la liste est écrite (#287) ; tant qu'elle est vide, aucune
  question de secteur n'est posée.
- **Les montants sont en dinars tunisiens** : `amount_unit: TND` est obligatoire dès qu'une condition porte sur
  `project.investment_amount`, et le profil refuse tout montant, nombre d'emplois ou surface négatif. Un seuil écrit en
  milliers ou en millions dans le texte se convertit en dinars dans le catalogue, la citation restant celle du texte.

## Lecture carte (#198)

Quatre lectures servent la carte du site Dalila, par HTTP (`adapters/http.py`, préfixe `/dalila`) et par le
contrat (`zone_markers`, `zone_map`, `zone_lots`, `lot_detail`). Ce ne sont pas des outils de l'agent : elles
n'entrent pas dans `TOOLS`.

- `zone_markers` : les zones **visibles** seulement, triées par code, avec le centre enregistré par l'AFI
  (`centre_status == "ok"` seulement ; sinon `centre = None`, aucun centroïde n'est calculé).
- `zone_map` : le contour de la zone (`MapShape`, géométrie servie seulement si le statut est `ok`) et sa fiche
  complète (`ZoneSheet`).
- `zone_lots` : les lots de la zone, chacun avec ses empreintes (`footprints`, 0 à n, appariées sur
  `lot_id` seulement) et le statut de géométrie du lot ; les empreintes sans lot (`lot_id = None`) vont dans
  `unmatched_footprints`. Aucun appartement approximatif (`'5'` ne rejoint pas `'05'`).
- `lot_detail` : la fiche du lot et la proximité **de sa zone** (`scope = "zone"`) : les distances depuis le lot
  lui-même sont dans `sheet.services`. Le front doit l'étiqueter « distances de la zone ».

Seules les tables de `EXPOSED_TABLES` sont citées ; les titulaires et les conversations ne sont jamais lues.
`state_code` reste un entier brut (`code_meanings: "undocumented"`). Une zone masquée ou inconnue est refusée
(`zone_hidden`, `not_found`), et sans import les quatre routes répondent `data_not_imported`.

## Ce qu'une personne doit encore faire

- Vérifier à la main quelques réponses contre les données de l'AFI (un lot, une zone, une distance, un classement).
- Confirmer avec l'AFI la correspondance des identifiants d'équipement, la colonne de surface retenue, les poids et
  les distances maximales du classement.
- Le module aide à décider, il ne décide rien : aucun outil n'attribue, n'approuve, ne signe, ne notifie ni ne paie.

## Limites

- Une nature d'équipement sans ligne pour la zone cite la ligne de la zone consultée, pas un compte : l'absence
  d'une ligne ne peut pas être citée par une ligne.
- Les unités des surfaces et des prix ne sont pas documentées dans l'export ; elles sont restituées telles quelles.
- Les lots d'une zone masquée, retenue ou inconnue sont écartés et comptés par raison.
- Une distance d'équipement dans une autre unité que `km` est inconnue (`unexpected_unit`), jamais convertie.

## Lancer les vérifications

Depuis `platform/` :

```
lint-imports
pytest modules/dalila_tools -rs
```

Les tests `test_real_*.py` portent le marqueur `dalila_dump` : ils s'exécutent sur une base où l'import réel existe
(commande d'import de `dalila_data`) et sont ignorés proprement sinon. Ils n'impriment que des comptes et des formes,
jamais un nom, une valeur ou une zone.
