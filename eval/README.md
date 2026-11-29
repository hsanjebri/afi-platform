# eval — jeux d'évaluation et notation

Jeux de test de Dalila et de Rassed, séparés des tests unitaires de `platform/`. Un jeu est un fichier
YAML versionné ; une seule commande les charge, les note et imprime l'exactitude par langue et par tâche.

**Le dépôt est public : tous les jeux sont inventés.** Aucune entreprise, personne, adresse, téléphone,
montant ou date réels, aucune donnée AFI, aucune donnée confidentielle ou personnelle. Les zones, lots
et dossiers sont fictifs (`TEST-A-07`, « Zone fictive Alpha »…). Le chargeur refuse les adresses e-mail,
les numéros `+216`, les suites de 8 chiffres ou plus et les numéros groupés (8 chiffres ou plus une fois
enlevés les espaces, points et tirets entre groupes de chiffres ; les dates `AAAA-MM-JJ` sont exemptées).

## Contenu

```
eval/
  languages.yaml          registre : 8 langues, 9 variétés (aeb-Latn est la variante latine de aeb)
  worlds/dalila.yaml      monde fictif : six contextes, un fait par ligne « nom: valeur »
  dalila/
    fact_exact/<code>.yaml   13 questions par variété
    no_answer/<code>.yaml    7 questions par variété (le bon comportement est de s'abstenir)
    speech/manifest.yaml     transcription : en attente, 0 élément, pas d'audio
  rassed/
    legal_citation/{fr,ar,en}.yaml   12 éléments chacun : 10 citations d'articles + 2 abstentions
    calculation/rules.yaml        45 scénarios de calcul
```

Total : 23 fichiers, 261 éléments (117 faits + 63 sans-réponse + 36 juridiques + 45 calculs + 0 parole).
Les neuf variétés : `fr ar en de tr aeb aeb-Latn arq ayl`. Chaque variété a 13 + 7 éléments Dalila ;
`fr`, `ar` et `en` ont en plus 12 éléments juridiques chacun.
Les lignes legal_citation, anglais compris, sont notées par l'auto-test.

## Lancer la commande

Depuis `platform/` :

```
python -m app.evaluation                       # rapport complet
python -m app.evaluation --system self-test    # auto-test partout, même pour le calcul
python -m app.evaluation --error-rate 0        # auto-test parfait : 100,0 % partout
python -m app.evaluation --failures            # ajoute les identifiants des éléments en échec
python -m app.evaluation --json                # même rapport en JSON (clés triées, sans horodatage)
python -m app.evaluation --sets DIR --seed N   # autre dossier de jeux, autre graine
```

Code de sortie : 0 après l'impression d'un rapport, y compris quand une cible n'est pas atteinte (les
cibles n'échouent jamais la commande) ; 2 pour un jeu invalide, un dossier sans jeu ou un argument
incorrect, avec un message `Refusé : <fichier>: <élément ou en-tête>: <raison>` sur la sortie d'erreur.
La sortie est identique à l'octet près d'une exécution à l'autre.

## Lire le rapport

- L'en-tête donne le nombre de jeux, d'éléments, de langues (8) et de variétés (9).
- Le tableau principal a une ligne par produit, tâche, langue et système :
  `Produit | Tâche | Langue | Système | n | Justes | Score | Cible | À confirmer`.
  L'arabe tunisien en écriture arabe s'affiche `aeb (arabe)`, l'arabizi `aeb-Latn (aeb, arabizi)`.
  Les jeux en attente s'affichent `en attente`, sans score.
- « Par tâche » donne les totaux par tâche et système ; « Par langue » donne 8 lignes de langue par
  système, l'arabizi étant compté dans `aeb` et détaillé sur une ligne indentée `dont …`.
- La colonne « Cible » donne la cible, suivie de `(à confirmer)` quand elle l'est. Une cible manquée est
  affichée, jamais bloquante. Sur une ligne d'auto-test, la cible est suivie de `— non mesuré` : le score
  d'un auto-test n'est jamais comparé à la cible.
- Avec `--failures`, chaque échec d'auto-test porte `(auto-test)` ; en JSON, chaque entrée de `failures`
  porte `system` et `system_kind`.
- La colonne « À confirmer » compte les éléments juridiques et les scénarios de calcul dont l'attente
  n'est pas établie (`expectation_status: to_confirm`).

## Questions sans réponse : le sujet absent

Chaque élément `no_answer` déclare `absent_topic`, une clé courte (`prix_lot_test_z_99`,
`tarif_electricite`, `acheteur_lot`, `date_prochaine_seance_commission`, `cout_raccordement_eau`) qui
nomme ce que la question demande et que le contexte ne contient pas. Règle : le monde fictif range ses
faits sous des clés nommées, donc `absent_topic` ne doit être **aucune des clés** du contexte
(`context_ref`) de l'élément ; pour le modèle N1, le lot `TEST-Z-99` ne doit figurer dans aucune valeur
du monde. Un test sur les jeux commités fixe les sept modèles (N1 à N7) à leur contexte et à leur sujet
dans les neuf variétés. **Ce contrôle porte sur le sujet déclaré** : il ne vérifie pas que la question
le demande vraiment ; la formulation n'est couverte que par la relecture d'une personne.

## Ce qui est réel, ce qui est un auto-test

- **Calcul (réel).** Les 45 scénarios de `rassed.calculation.rules` appellent le vrai code de
  `proc_rules` par son contrat ; les valeurs attendues ont été calculées à la main, jamais avec le
  code testé. La ligne s'affiche `proc_rules (produit)` ; toute régression (échéance, pénalité, seuil)
  la fait baisser sous 100,0 %.
- **Tout le reste est un auto-test.** Aucun système Dalila ni agent juridique n'existe encore. Un
  adaptateur de référence répond juste ou faux selon un taux d'erreur fixé (défaut 20 %, graine 0).
  Ses lignes portent `auto-test (simulé)` et le rapport affiche la bannière `AUTO-TEST`. Ces chiffres
  vérifient la chaîne de notation, **jamais la qualité d'un produit**.
- **Calcul à confirmer.** `calc.alert.05` et `calc.alert.06` reposent sur un délai d'escalade que le
  catalogue de règles ne donne pas (le code le suppose et le marque à confirmer) : ils sont
  `expectation_status: to_confirm` et comptés dans « À confirmer » de la ligne de calcul.
- **Parole : en attente.** `dalila.speech_transcription.pending` n'a ni élément ni fichier audio ; la
  cible (taux d'erreur de mots 0,25) est à confirmer.

## Juridique : attentes et cibles à confirmer

Aucun texte de loi versionné n'est dans le dépôt. Chaque élément juridique est donc
`expectation_status: to_confirm`, avec `expected_version: null` ; les articles viennent du catalogue
`data/rassed/rules/rules_draft.yaml` (champ `source_ref`). Aucun élément n'est `verified` tant qu'un
texte n'est pas commité. La cible juridique (0,90) et celles de Dalila sont `to_confirm` ; seule la cible
du calcul (1,00) est convenue.

## Ajouter un jeu

1. Créer un fichier `*.yaml` sous `eval/dalila/` ou `eval/rassed/` (tout fichier de ces dossiers doit
   être un jeu valide ; les fichiers de support restent hors de ces dossiers).
2. En-tête : `format: afi-eval/1`, `set_id` unique (`^[a-z0-9]+(\.[a-z0-9_-]+)+$`), `version` (`"1.0.0"`),
   `product`, `task`, `status` (`active` avec au moins un élément, ou `pending`), `synthetic: true`,
   `description` en français, `target` facultative (`metric`, `value` entre guillemets, `status`).
3. Éléments selon la tâche : `fact_exact` (`question`, `context_ref`, `required_facts` : identifiants et
   entiers, présents dans le contexte), `no_answer` (`reason`, `absent_topic`), `legal_citation` (`expect`,
   `expected_text_id`, `expected_article`, `expected_version`, `expectation_status`, `source_path`,
   `source_ref`), `calculation` (`function` de la liste autorisée, `inputs`, `note`, `expected`),
   `speech_transcription` (`reference`, `audio_path`).
4. Dates et montants s'écrivent entre guillemets (`"2026-01-15"`, `"120000"`) ; aucun flottant.
5. Pour une nouvelle langue, l'ajouter à `languages.yaml` (le chargeur exige exactement 8 langues).
   La `language` de chaque élément doit être celle de son fichier (dernière partie du `set_id`, sans
   tenir compte de la casse : `aeb-latn` pour `aeb-Latn`) ; sinon le chargeur refuse l'élément.
6. Monter `version` (MAJOR.MINOR.PATCH) à tout changement d'un élément, puis lancer la commande et
   `pytest app/evaluation` : les tests comptent les jeux et les éléments exacts.

## À relire : questions écrites sans lecteur natif

Les questions allemandes (`de`), turques (`tr`), dialectales et arabizi ont été écrites sans relecture
par un locuteur natif ; elles demandent une relecture avant de servir de référence. Ordre de relecture :

1. **Libyen (`ayl`)** en premier : `ayl.fact.01` à `ayl.fact.08` et `ayl.none.01` à `ayl.none.05`
   (`eval/dalila/fact_exact/ayl.yaml`, `eval/dalila/no_answer/ayl.yaml`).
2. **Algérien (`arq`)** : `arq.fact.01` à `arq.fact.08` et `arq.none.01` à `arq.none.05`.
3. **Orthographe arabizi (`aeb-Latn`)** : `aeb-latn.fact.01` à `aeb-latn.fact.08` et
   `aeb-latn.none.01` à `aeb-latn.none.05` (chiffres pour les lettres : 3, 7, 9 ; choix de graphie).

Puis le tunisien en écriture arabe (`aeb`), l'allemand (`de`) et le turc (`tr`). Une correction de
formulation monte la `version` du jeu concerné.

## Limites connues

- **Le fait attendu doit « apparaître » dans la réponse.** Une réponse hésitante ou niée (« 120 ou
  150 », « pas 120 ») ou qui énumère tous les faits du contexte est notée juste. Un contrôle de faits
  interdits est une suite à faire.
- **Le sujet absent est déclaré, pas déduit** (voir plus haut) : la formulation d'une question sans
  réponse n'est vérifiée que par relecture.
- **L'image Docker contient les jeux inventés** (`COPY eval /srv/eval` dans `platform/Dockerfile`) :
  aucune donnée AFI, mais le contenu des jeux voyage avec l'image.

## Jeux de décision et seuils (#24)

`eval/decide/{language_detect,concept_decide,briefing_route}.yaml` : des jeux de départ (choix fermé : un texte,
des options, la bonne option, un niveau `public` ou `internal`), inventés comme les autres. Ils servent à
exercer le banc ; leur caractère synthétique interdit de produire une mesure applicable.
Le banc envoie les requêtes que la production envoie (mêmes constructeurs) ; le seuil est dérivé par le code
(`app/evaluation/thresholds.py`) : la plus petite probabilité dont l'ensemble accepté a une précision d'au
moins 0,90 sur au moins 10 réponses. Jamais par un modèle.

Sans `--live`, aucun modèle n'est appelé et le rapport est étiqueté « simulé » : il n'est jamais appliqué.
Les blocs commités dans `platform/modules/inference/registry.yaml` sont des substituts « simulé »
(`report: simulated:not-run`), ignorés par les consommateurs, qui gardent leur constante provisoire.

Une mesure applicable exige un jeu non synthétique, public ou interne et sans données personnelles.
Le chargeur actuel impose `synthetic: true` : il faut d'abord une évolution du chargeur et des jeux adaptés.
`--live` refuse les jeux actuels avant tout appel. Ensuite, étapes pour l'opérateur (clés et modèles réels requis) :

1. `cd platform && python -m app.evaluation.decide_benchmark --task <tâche> --model <modèle> --out <dossier> --live`
2. Relire le rapport, puis recopier le bloc `registry_block` imprimé sous `thresholds:` du registre
   (`basis: measured`, `report` = identifiant du rapport). Un humain valide ; rien n'est écrit automatiquement.
3. Changer le modèle, ses options, le prompt ou les options de décision rend les empreintes périmées : le bloc
   n'est plus appliqué tant que le banc n'a pas été relancé.
