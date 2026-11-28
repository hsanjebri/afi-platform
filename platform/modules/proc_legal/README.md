# Module `proc_legal`

## Objet

Garder les textes juridiques (décret des marchés publics, guides de l'ONMP) **par article et par version**,
les restituer mot pour mot avec leur citation, et les rechercher. Aucun texte n'est généré : le module ne fait
aucun appel `generate`, un article est toujours renvoyé tel que stocké.

## Aucun texte réel n'est livré

Le dépôt est public et **ne contient aucun texte juridique réel**. Les quatre fichiers de
`modules/proc_legal/tests/fixtures/` sont des phrases **inventées**, marquées `fictitious: true`
(« texte fictif ») : ils servent aux tests seulement. **Tant qu'une personne n'a pas chargé les vrais textes,
les consultations et les recherches ne renvoient rien** (`GET /health` indique `corpus: "empty"`, puis
`"fictitious_only"` si seuls des textes fictifs sont chargés, puis `"loaded"`).

## Charger le corpus (étape à la charge d'une personne)

1. Obtenir le décret consolidé en **français et en arabe**, et les guides de l'ONMP.
2. Écrire **un fichier YAML par texte, par version et par langue**, avec `fictitious: false`.
3. Lancer, depuis `platform/` :

   ```
   rassed import-legal decret_v2018_fr.yaml decret_v2018_ar.yaml guide_onmp_fr.yaml
   ```

La commande traite chaque fichier à part : un fichier refusé n'arrête pas les suivants, et le code de sortie
est 2 si au moins un fichier a échoué. Elle affiche un rapport JSON par fichier (`status` : `imported` ou
`unchanged`, `articles`, `indexed`, `index_error`). Un refus affiche `Refusé : <motif>`, tout autre échec
`Échec : <nom de classe>` : jamais le contenu d'un fichier. Un fichier marqué fictif est refusé sans l'option
`--fictitious` (réservée aux essais).

### Format d'un fichier source (exemple inventé)

```yaml
text_id: fictif-decret-achats      # ^[a-z0-9][a-z0-9-]{0,63}$
title: "Décret fictif de test (texte fictif)"
rank: decree                       # law | decree | order | circular | guide
label: legal                       # legal | internal | recommendation
version: v1                        # ^[a-z0-9][a-z0-9.-]{0,63}$
effective_date: 2018-08-01
published: 2018-07-15              # facultatif
language: fr                       # fr | ar
source_url: null                   # facultatif
fictitious: true                   # obligatoire, sans valeur par défaut
articles:                          # exactement un de `articles` ou `body`
  - {key: "1", heading: "Article premier", text: "Phrase inventée (texte fictif)."}
# body: |                          # texte brut, découpé par le découpeur d'articles
```

Le rang et l'étiquette doivent s'accorder : `law`, `decree` et `order` exigent `legal` ; `guide` exige
`recommendation` ; `circular` accepte les deux. `contractual` n'est pas une étiquette du corpus.

### Découpeur d'articles (forme `body`) et ses limites

- Un titre d'article est au début d'une ligne : `Article` / `Art.` puis `premier`, `1er` ou un nombre, suffixe
  facultatif (`bis`, `ter`...) ; en arabe `الفصل` puis `الأول` ou un nombre (chiffres latins, arabo-indiens ou
  persans), suffixe `مكرر`... Les tatweel et les voyelles brèves sont ignorés pour la détection seulement.
- Le texte avant le premier titre n'est pas un article ; son nombre de caractères est signalé.
- **Limite** : une ligne qui commence comme un titre mais n'en est pas un (« Article 50 du présent décret... »
  en début de ligne) fait **refuser** la source (`ambiguous_heading`) plutôt que de fusionner deux articles.
  La personne fournit alors la forme structurée `articles`.
- Refus : aucun titre (`no_article`), la même clé deux fois (`duplicate_article`), un article vide sauf s'il
  porte le marqueur d'abrogation (`empty_article`).
- Un texte contenant NUL ou un caractère non encodable en UTF-8 est refusé (`unsupported_character`).

## Versions immuables

Une version est identifiée par `(text_id, version)` ; chaque langue est importée séparément et empreinte
(SHA-256). Réimporter le même contenu ne change rien (`unchanged`). Un contenu différent sous la même version
est refusé (`content_differs`), ainsi qu'un rang différent (`rank_differs`), des champs de version différents
entre deux langues (`version_fields_differ`) ou une date d'effet déjà prise (`effective_date_taken`). Une
correction se publie comme **nouvelle version**. En PostgreSQL, des déclencheurs refusent `UPDATE` et `DELETE`
sur les tables du corpus.

## Consultation et recherche

- **Consultation** `get_article(text_id, article, version=None, at=None)` : la version demandée, sinon celle
  dont la date d'effet est la plus grande jusqu'à `at`, sinon la plus récente. `version` et `at` ensemble sont
  refusés. Le résultat porte les deux langues ; une langue absente est `None` et listée dans
  `missing_languages` (rien n'est traduit ni substitué).
- **Version courante** : pour chaque `(texte, langue)`, la version existante dans cette langue dont la date
  d'effet est la plus grande. Un amendement en français seul ne cache pas le texte arabe précédent.
- **Recherche** `search(query, k=5, language=None, text_id=None, all_versions=False)` : par défaut, seulement
  la version courante (le filtre est appliqué dans la requête de `retrieval`, pour que l'historique ne chasse
  pas la version en vigueur). Chaque résultat porte l'article, la version, la langue, l'étiquette
  (`legal`, `recommendation`...), la date d'effet, l'indicateur `fictitious` et un extrait qui est toujours un
  morceau exact du texte stocké.
- Corpus vide ou langue jamais importée : liste vide.

### Index non à jour (`indexed=False`)

L'index de recherche est dérivé du stockage. Si l'indexation échoue (par exemple aucun modèle d'embedding
disponible), l'import réussit quand même : le rapport indique `indexed: false` et `index_error` (nom de classe).
La consultation par article continue de fonctionner ; la recherche répond `SearchUnavailable("index_incomplete")`
(HTTP 503) tant qu'une version couverte n'est pas indexée. **Pour réessayer**, relancer la même commande
`rassed import-legal` sur le même fichier : le rapport dit `unchanged` et ré-indexe (`indexed: true`).

### Limite connue : arabe et texte intégral

La recherche utilise `retrieval` (vecteurs + texte intégral PostgreSQL, configuration `simple`, sans
racinisation). En arabe, une forme avec préfixe attaché (و, ال) ne correspond pas à sa forme nue dans la moitié
texte intégral ; la moitié vectorielle couvre le sens (voir `modules/retrieval/README.md`).

## Réglage du stockage

`LEGAL_STORE` : `db` (défaut, PostgreSQL schéma `proc_legal` + index `retrieval`) ou `memory` (tests : stockage
et index en mémoire, déterministes). La suite de tests force `memory`.

## Routes (lecture seule) et rôles

Rôles autorisés : ceux de la lecture des AO (`READ_TENDERS`) et `legal_admin`.

- `GET /legal/texts`
- `GET /legal/texts/{text_id}/articles/{article}?version=&at=`
- `GET /legal/search?q=&k=&language=&text_id=&all_versions=`

Aucune route n'écrit : le chargement se fait uniquement par `rassed import-legal`.

## Tests

`pytest modules/proc_legal app/tests/test_cli_import_legal.py app/tests/test_legal_through_retrieval.py` ; le
dernier a besoin de PostgreSQL et traverse le vrai module `retrieval` avec l'embedder factice déterministe.
