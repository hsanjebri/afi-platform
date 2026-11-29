# Plan #287 — vocabulaire des secteurs d'investisseurs (dalila_tools)

## Constat
Le texte de l'issue ne correspond pas au dépôt : pas d'étape « secteur » dans la conversation, pas de vue Insights
par secteur, pas de `sector_labels`, pas de plafond de 32 caractères, pas de `other` réservé, pas de citation par
secteur. Les étapes conversation et Insights relèvent de #232 et ne sont **pas** construites ici.

## Unité A — forme du vocabulaire (code, livrée)
- `models.SectorLabel` : `slug` (`[a-z][a-z0-9_]*`, 32 caractères au plus, `other` refusé), `label_fr`, `label_ar`
  non vides, `label` (type de règle, requis pour résoudre la citation) et `citation`.
- `Catalogue.sector_labels` remplace `sectors:` (la clé disparaît du YAML ; `Catalogue.sectors` devient une
  propriété dérivée, ordre du fichier). Slugs uniques.
- `verify_citations` parcourt aussi les secteurs (id `sector:<slug>`) ; `current()` refuse tout secteur dont la
  citation ne résout pas (échec fermé, sans écho de l'extrait).
- `contract.sector_labels()` (copie, ordre du fichier) ; `contract.incentive_sectors()` en dérive.
- Tests : `test_catalogue_sector_vocabulary.py`, `test_catalogue_citations.py`, `test_catalogue_guards.py`,
  `test_contract_vocabulary.py`.

## Unité B — données (bloquée : saisie humaine)
Il faut qu'une personne apporte (1) le texte source au format `proc_legal` dans `config/texts/` et (2) les slugs,
libellés FR/AR et la citation (article, version, extrait) de chaque secteur. Rien n'est inventé : le catalogue
reste vide. Une fois fournis : entrées `sector_labels:` telles quelles, `config/texts/README.md` mis à jour, test
« catalogue livré : secteurs non vides et cités ».

## Hors périmètre (#232)
Étape `sector` de `dalila_conversation`, vue Insights par secteur (seuil de 5 sessions par cellule et règle du
jour entier de #232).

## Vérification
`cd platform && python -m pytest modules/dalila_tools -x -q && lint-imports`
