# Plan #287 — vocabulaire des secteurs d'investisseurs (dalila_tools)

## Constat
Le texte de l'issue ne correspond pas au dépôt : pas d'étape « secteur » dans la conversation, pas de vue Insights
par secteur, pas de plafond de 32 caractères, pas de `other` réservé, pas de citation par secteur. Les étapes
conversation et Insights relèvent de #232 et ne sont **pas** construites ici.

## Forme retenue après la fusion de main
#232 a livré la forme du vocabulaire pendant que cette branche était ouverte (`sectors:` en liste, plus
`sector_labels:` en dictionnaire, `SectorOption`, `contract.incentive_sector_options()`), et la conversation la
consomme. La fusion garde cette forme et y ajoute l'apport de #287 :

- `Catalogue.sectors` : slugs `[a-z][a-z0-9_]{0,31}`, uniques, `other` et `not_asked` refusés, ordre du fichier.
- `Catalogue.sector_labels` : un `fr` et un `ar` par slug (1 à 60 caractères une fois les espaces retirés), et,
  quand la personne qui écrit le vocabulaire cite sa source, `label` (type de règle) et `citation` ensemble.
- `verify_citations` parcourt aussi les secteurs cités (id `sector:<slug>`) ; `current()` refuse tout secteur dont
  la citation ne résout pas (échec fermé, sans écho de l'extrait).
- `contract.incentive_sectors()` (slugs) et `contract.incentive_sector_options()` (slug et deux libellés) restent
  la surface publique de #232 : c'est ce que lit `dalila_conversation`.
- Tests : `test_catalogue_sectors.py`, `test_catalogue_citations.py`, `test_catalogue_guards.py`,
  `test_contract_vocabulary.py`.

## Unité B — données (bloquée : saisie humaine)
Il faut qu'une personne apporte (1) le texte source au format `proc_legal` dans `config/texts/` et (2) les slugs,
libellés FR/AR et la citation (article, version, extrait) de chaque secteur. Rien n'est inventé : le catalogue
reste vide. Une fois fournis : `sectors:` et `sector_labels:` (avec `label` et `citation`) tels quels, `config/texts/README.md` mis à jour, test
« catalogue livré : secteurs non vides et cités ».

## Hors périmètre (#232)
Étape `sector` de `dalila_conversation`, vue Insights par secteur (seuil de 5 sessions par cellule et règle du
jour entier de #232) : livrées par #232 sur main, non modifiées ici.

## Vérification
`cd platform && python -m pytest modules/dalila_tools -x -q && lint-imports`
