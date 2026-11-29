# Textes cités par le catalogue

Ce dossier contient les **textes** que citent les entrées de `../catalogue.yaml` : la loi d'investissement, ses
décrets d'application (incitations, zones de développement régional) et les règles écrites de l'AFI, chacun avec sa
version officielle. **Aucun texte n'est encore fourni** : le dossier ne contient que ce mode d'emploi, et le
catalogue reste vide tant qu'une personne n'a pas apporté les textes avec leur version (issue #132, unité U3).

## Format

Un fichier YAML par **texte, version et langue**, au format source de `proc_legal` (le même que
`modules/proc_legal/tests/fixtures/`) :

```yaml
text_id: loi-investissement-2016-71      # ^[a-z0-9][a-z0-9-]{0,63}$
title: "Loi n° 2016-71 du 24 décembre 2016"
rank: law                                 # law, decree, order, circular, guide
label: legal                              # legal ou recommendation (internal et contractual n'ont pas de format)
version: "2016-12-24"                     # version officielle, telle que publiée
effective_date: 2016-12-24
published: 2016-12-24                     # facultatif
language: fr                              # fr ou ar
source_url: "https://..."                 # facultatif
fictitious: false                         # TOUJOURS false ici : un texte de ce dossier est un texte réel
articles:
  - key: "52"                             # clé canonique d'article (proc_legal la normalise)
    heading: "Article 52"
    text: "…texte verbatim de l'article…"
```

Le corps (`body: |`) est aussi accepté ; `proc_legal` en découpe les articles.

## Ce que le catalogue doit citer

Chaque entrée **active** porte une citation complète :

```yaml
citation:
  text: "Loi n° 2016-71 du 24 décembre 2016"   # titre lisible
  text_id: loi-investissement-2016-71          # le fichier ci-dessus
  article: "Art. 52"                           # normalisé par proc_legal ("52")
  version: "2016-12-24"                        # la version citée
  quote: "…extrait verbatim de cet article…"   # la preuve contre l'invention
```

`platform/modules/dalila_tools/catalogue.py` (`verify_citations`) vérifie, dans cet ordre, que le libellé a un
format dans le dépôt, que le texte existe, que la version existe, que la source n'est pas fictive, que le libellé
de la source est celui de l'entrée, que l'article existe (dans toutes les langues) et que la citation est un
extrait **verbatim** de cet article. Cette comparaison normalise seulement Unicode NFC et les espaces ; les
apostrophes et les diacritiques ne sont pas rapprochés, pour qu'une citation inventée ne passe pas.

Une citation qui ne résout pas rend le chargement du catalogue impossible (`ConfigError`) ; le message ne cite que
l'identifiant de l'entrée et la raison, jamais l'extrait. Une entrée `to_confirm` est vérifiée aussi, pour ses
relecteurs, mais elle n'est pas refusée à l'exécution : elle n'est pas une règle.

## Interdits

- Écrire un texte, un seuil, un taux, une durée ou un groupe de zone **de mémoire** ou depuis un modèle de langage :
  tout vient d'un texte officiel présent ici, avec sa version, et il est cité.
- Écrire un texte fictif dans ce dossier, ou y copier les fixtures de `proc_legal` (elles sont marquées
  `fictitious: true` et servent uniquement aux tests).
- Interpréter les codes `zone_devreg` / `zone_type` sans la correspondance écrite de l'AFI : aucune condition sur
  `zone.regional_development` ou `zone.zone_type` ne peut être écrite sans elle.
