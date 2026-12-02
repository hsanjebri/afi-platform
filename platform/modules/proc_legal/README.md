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
   rassed import-legal decret_v2018_fr.yaml decret_v2018_ar.yaml guide_onmp_fr.yaml --by op-017
   ```

   `--by` (facultatif) prend l'identifiant de l'opérateur qui lance l'import (comme dans le module `identity`), jamais un nom ; sans lui, l'acteur journalisé est `system`.

La commande traite chaque fichier à part : un fichier refusé n'arrête pas les suivants, et le code de sortie
est 2 si au moins un fichier a échoué. Elle affiche un rapport JSON par fichier (`status` : `imported` ou
`unchanged`, `articles`, `indexed`, `index_error`). Un refus affiche `Refusé : <motif>`, tout autre échec
`Échec : <nom de classe>` : jamais le contenu d'un fichier. Un fichier marqué fictif est refusé sans l'option
`--fictitious` (réservée aux essais).

### Les quatre garde-fous du chargement

1. **Import journalisé.** Chaque import réussi (nouveau ou `unchanged`) écrit une entrée dans le journal d'audit
   (module `audit`), **après** l'enregistrement dans la base. Clé de dédoublonnage
   `proc_legal.import:<text_id>:<version>:<langue>` : une seule entrée par texte, version et langue, quel que soit
   le nombre de relances. L'acteur est la valeur de `--by` (type `user`), sinon `system` (type `system`) ; un acteur
   vide, de plus de 200 caractères ou contenant NUL est refusé (`ValueError("invalid_actor")`) avant tout
   enregistrement. L'entrée ne porte que des comptes (`articles`, `preamble_chars`) et la référence du texte,
   jamais de contenu. Si l'écriture du journal échoue, la version reste enregistrée mais la commande échoue
   (`Échec : AuditWriteFailed`, code 2) : **relancer la même commande** écrit l'entrée manquante, sans doublon.
2. **Version future refusée.** Une version dont la date d'effet est postérieure à aujourd'hui est refusée
   (`effective_date_in_future`) avant tout enregistrement. « Aujourd'hui » se calcule à l'heure de Tunis
   (`Africa/Tunis`), pas en UTC : une version datée du jour même est acceptée, y compris juste après minuit à Tunis.
3. **Panne du stockage sans détail.** Une panne de la base, un schéma absent (migrations non appliquées,
   classe `StoreNotMigrated`) ou une URL de base invalide deviennent `CorpusUnavailable(<nom de classe>)` : les
   routes répondent **503** avec un message fixe, la commande répond `Échec : CorpusUnavailable`. Ni DSN, ni SQL,
   ni paramètres, ni texte juridique n'apparaissent dans une réponse, un journal ou une sortie.
4. **Lecture stricte des sources.** Sont refusés : toute étiquette YAML explicite (`!!python/...`, `!!str`, etc.,
   `unsupported_value`) ; tout type de valeur autre que texte, nombre, booléen, nul, date, liste ou dictionnaire
   (`unsupported_value`) ; un NUL ou un substitut isolé dans un texte (`unsupported_character`) ; un nombre non
   fini, `.nan` ou `.inf` (`non_finite_number`) ; un fichier qui n'est pas en UTF-8 (`not_utf8`). Le mot `NaN`
   écrit comme **texte** (`"NaN"`) reste valide. Un refus ne cite jamais la valeur fautive.

**Suite hors périmètre** : l'assistant juridique (recherche dans le corpus) verra désormais
`CorpusUnavailable` quand le stockage tombe ; son traitement reste à faire dans un travail séparé.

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

- **Le découpeur refuse, il ne devine pas.** Une ligne est un *candidat titre* si, une fois retirés les espaces de
  tête, la décoration de tête (`*`, `_`, `#`, guillemets, puces, tirets) et les caractères invisibles (largeur
  nulle, BOM, contrôles bidirectionnels, trait d'union conditionnel), elle commence par `article` ou `art`
  (avec ou sans point, toute casse) en français, ou `الفصل` en arabe, suivi de la fin de ligne ou d'un caractère
  qui n'est pas une lettre (`Articles`, `articulation`, `الفصلية` ne sont pas des candidats). Un candidat est soit
  un titre **net**, soit **refusé** (`ambiguous_heading` avec le numéro de ligne) ; il n'est jamais gardé comme
  texte.
- Titre net accepté, au début de la ligne, sans espace ni décoration devant : `Article` ou `Art.` (avec point), un
  espace ou plus, puis `premier`, `1er` ou un nombre de 1 à 4 chiffres, suffixe facultatif (`bis`, `ter`...),
  marque facultative `(nouveau)`, puis la fin de ligne ou un séparateur (`-` `–` `—` `.` `:`) et le texte ; en
  arabe `الفصل`, un espace, `الأول` ou un nombre (chiffres latins, arabo-indiens ou persans), suffixe `مكرر`...
  Les tatweel et les voyelles brèves sont ignorés pour la détection seulement ; le titre et le texte sont
  stockés tels quels.
- Refusés, même s'ils sont sans ambiguïté pour un lecteur : ligne indentée, `Art 2` sans point, `Article N° 2`,
  `**Article 2**`, `الفصل٢` (chiffre collé), caractère invisible dans le titre, nombre écrit en lettres
  (`Article deux`, `deuxième`, `الفصل الخمسون`, `الثاني عشر`...), et toute ligne de texte qui commence par le mot
  du titre (« Article 5 du présent décret s'applique »). Le refus excessif est voulu : une fusion silencieuse de
  deux articles est la pire erreur d'un corpus juridique.
- **Que faire d'un refus** : reformuler la ligne (la recouper pour qu'elle ne commence pas par `Article`/`الفصل`),
  corriger le titre sous une forme nette, ou fournir la forme structurée `articles:`, qui n'est jamais découpée.
- Le texte avant le premier titre n'est pas un article ; son nombre de caractères est signalé.
- Refus : aucun titre (`no_article`), la même clé deux fois (`duplicate_article`), un article vide sauf s'il
  porte le marqueur d'abrogation (`empty_article`).
- Un texte contenant NUL ou un caractère non encodable en UTF-8 est refusé (`unsupported_character`).

## Versions immuables

Une version est identifiée par `(text_id, version)` ; chaque langue est importée séparément et empreinte
(SHA-256). Réimporter le même contenu ne change rien (`unchanged`). Un contenu différent sous la même version
est refusé (`content_differs`), ainsi qu'un rang différent (`rank_differs`), des champs de version différents
entre deux langues (`version_fields_differ`) ou une date d'effet déjà prise (`effective_date_taken`). Une
correction se publie comme **nouvelle version**. Comme toute version enregistrée a une date d'effet au plus égale
à la date du jour à Tunis au moment de l'import, la version « la plus récente » (consultation sans `version` ni
`at`) est toujours une version déjà en vigueur à l'import. Les versions enregistrées avant ce garde-fou ne sont
pas revérifiées. En PostgreSQL, des déclencheurs refusent `UPDATE` et `DELETE`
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

Si le stockage tombe ou si le schéma n'est pas migré, chaque route répond **503** avec un message fixe, sans
détail (voir garde-fou 3). La recherche répond aussi 503 quand l'index est incomplet.

## Tests

`pytest modules/proc_legal app/tests/test_cli_import_legal.py app/tests/test_cli_import_legal_safeguards.py
app/tests/test_api_legal_unavailable.py app/tests/test_legal_through_retrieval.py` ; les garde-fous sont couverts
par `modules/proc_legal/tests/test_import_safeguards.py`, `test_store_unavailable.py` et les deux fichiers
`*_safeguards.py` / `*_unavailable.py` de `app/tests/`. `test_legal_through_retrieval.py` a besoin de PostgreSQL et traverse le vrai module `retrieval` avec l'embedder factice déterministe.

## Corpus chargé en local (e2e, 29/11/2026)

`platform/scripts/build_legal_corpus.py` transforme les originaux téléchargés (hors dépôt, dossier `corpus/` ignoré
par git) en fichiers YAML pour `rassed import-legal`, par nettoyages **mécaniques uniquement** (NFKC, kashida,
parenthèses inversées par l'extraction RTL, en-têtes du JORT, espace manquant dans « الفصل9 ») :

- décret n° 2014-1039 du 13 mars 2014 (arabe, JORT n° 22) : 194 articles, version d'origine **non consolidée**
  (les modifications ultérieures ne sont pas chargées) ;
- guide d'accès des PME aux marchés publics (français, décembre 2016) : 40 sections, `recommendation` ;
- note AFI « غرامات التأخير » : 1 article, rang `circular`, étiquette `recommendation` (le catalogue n'accepte pas
  `internal` pour un texte du corpus).

L'indexation demande `OLLAMA_BASE_URL=http://localhost:11434/v1` (le suffixe `/v1` est requis : l'adaptateur appelle
`/embeddings` compatible OpenAI) et le modèle `bge-m3`.
