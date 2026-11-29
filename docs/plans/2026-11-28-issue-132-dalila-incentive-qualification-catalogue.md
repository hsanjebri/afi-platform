# Plan : issue #132, catalogue Dalila des incitations et qualifications, construit à partir de textes cités

- **Issue :** #132 (https://github.com/hsanjebri/afi-platform/issues/132), labels `features`, `dalila`, `wave-2`
- **Module :** `platform/modules/dalila_tools` (U5 touche `proc_legal` et exige une décision préalable)
- **Branche :** `issue-132-dalila-incentive-and-qualification-catal`
- **Date :** 2026-11-28

Le moteur existe déjà (#26, puis `ce0b2a7` et `bc77b90`). Cette issue est surtout du **contenu** (textes officiels et
entrées qui les citent) plus quatre garde-fous qui ne sont écrits qu'en prose. Le contenu ne peut être produit ni par
du code ni par un modèle : il attend qu'une personne fournisse les textes avec leurs versions.

## 0. Questions pour les responsables (l'implémenteur ne tranche pas)

| # | Question | Recommandation | Alternative |
|---|---|---|---|
| Q1 | Où vivent les textes réels ? | Commiter les textes officiels dans `dalila_tools/config/texts/` (actes publiés au JORT, publics) ; citations vérifiables hors ligne et en CI | (B) résoudre contre le corpus #48 en Postgres via `proc_legal.contract` : dépendance base de données à l'exécution, extension de périmètre, à traiter en issue séparée |
| Q2 | Règles écrites propres à l'AFI (`internal`, `contractual`) | Hors de cette PR ; garder `no_repo_format_for_label` | U5 : rang `internal_note` dans proc_legal, qui touche aussi l'assistant juridique |
| Q3 | Qui fournit chaque texte, quelle version, quelle URL officielle | Une personne, provenance nommée dans le corps de la PR | aucune : sans cela U4 ne démarre pas |
| Q4 | Vocabulaire des secteurs (slugs et catégorie du texte) | Pris de la liste sectorielle du texte cité, un slug par catégorie, écrit par une personne | aucune |
| Q5 | L'AFI a-t-elle une table écrite des codes `zone_devreg` / `zone_type` ? | Sans elle, conditions sur ces deux champs interdites (U2a) | si elle existe : issue de suivi qui la cite et lève le garde-fou |

**Repli si Q3 reste sans réponse :** livrer U0 à U3 seulement, étiqueter l'issue kata `needs-review`, laisser #132
**ouverte**. Ne pas la fermer avec un catalogue vide ni avec des entrées `to_confirm`.

## Unités

- **U0 : ménage.** Ce fichier ; rebase sur `origin/main` ; sujets de commit au format de la maison.
- **U1 : helpers de tests partagés** (`tests/catalogue_helpers.py`), aucun nouveau comportement, même nombre de tests.
- **U2 : garde-fous manquants** (un commit par sous-unité, chaque test échoue sans le changement, bornes incluses)
  - **U2a** : une condition sur `zone.regional_development` ou `zone.zone_type` est refusée sur toute entrée non `inactive`.
  - **U2b** : vocabulaire de secteurs fermé (`Catalogue.sectors`) ; un secteur de profil hors vocabulaire donne `undetermined`,
    jamais `does_not_apply`, pour les quatre opérateurs `eq`, `ne`, `in`, `not_in` ; `contract.incentive_sectors()`.
  - **U2c** : `Catalogue.amount_unit` (`TND`) obligatoire dès qu'une condition porte sur le montant ; valeurs de profil `>= 0`.
  - **U2d** : une entrée `to_confirm` n'expose pas sa citation à l'agent.
  - **U2e** : les textes sont livrés avec le paquet (test sur `pyproject.toml`).
- **U3 : les verrous livrés peuvent échouer.** Ils deviennent rouges sur un catalogue vide : ils entrent dans le **même
  commit** que les premières entrées (U4). Le test « aucune source écrite » de #26 reste, sur un `Catalogue` vide injecté.
- **U4 : textes, entrées et tests écrits à partir des textes.** BLOQUÉ sur Q1, Q3 et Q4. Par entrée : tests au seuil, juste
  après le seuil, valeur manquante ; test générique des bornes ; chiffres des conditions et des avantages présents dans
  l'article cité.
- **U5 (optionnelle, seulement si Q2 = oui) :** rang `internal_note` dans proc_legal. Recommandée comme issue séparée.

## Interdit dans ce changement

- Écrire un seuil, un taux, une durée, une liste de secteurs ou un groupe de zones de mémoire ou via un modèle ; inventer un
  fichier de texte pour qu'une citation se résolve ; copier les fixtures `fictitious: true` dans `config/texts/`.
- Marquer des entrées `to_confirm` pour faire passer la PR ; fermer #132 avec un catalogue vide.
- Conditions sur `zone.regional_development` / `zone.zone_type` sans table écrite de l'AFI.
- Formuler un avantage avec un chiffre absent de l'article cité ; tout texte qui accorderait ou promettrait une incitation
  (l'outil dit « s'applique selon l'article X », une personne décide, BF18).
- Étiqueter `internal` ou `contractual` sans U5 ; appeler loi une `recommendation`.

## Risques silencieux

1. Verrous verts sur catalogue vide (d'où U3).
2. Secteur inconnu sous `ne` / `not_in` lu comme « rempli » (d'où U2b sur les quatre opérateurs).
3. Unités : un seuil en millions contre un profil en dinars passe sans bruit ; U2c fixe une convention et une description.
4. Texte amendé après la version citée : vérifier dans la PR que la version est celle en vigueur et donner sa date.
5. `ge=0` sur `ProjectProfileInput` peut refuser des entrées envoyées aujourd'hui : relancer tout le dossier dalila_tools.
6. `current()` est mis en cache : toujours `monkeypatch` de `_loaded = None`.

## Vérification

`cd platform && python -m pytest modules/dalila_tools -rs && lint-imports`
