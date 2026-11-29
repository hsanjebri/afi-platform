# dalila_activities : activités autorisées et interdites d'une zone industrielle

Le module lit le cahier des charges d'une zone, propose par le code des lignes « activité, statut, article cité », fait
valider ce tableau par une personne, puis répond à deux questions : « telle activité est-elle permise dans cette zone ? »
et « ses voisins l'empêchent-ils ? ». Chaque réponse cite le document, la page et la phrase exacte. Aucun modèle n'est
appelé : les faits viennent du code, jamais d'un texte généré.

> Un document lu est une donnée, jamais une instruction : rien de ce qui est lu n'est écrit dans un journal, un message
> d'erreur, un rapport de commande ou le journal d'audit.

## Ce que fait le module, et ce qu'il ne fait pas

Il fait :

- extraire le texte des cahiers des charges d'une zone (`extract`) ;
- proposer des lignes par motifs de phrases français, chacune avec sa citation et l'étiquette « à valider » ;
- laisser un `dalila_admin` ajouter, corriger, rejeter des lignes, puis confirmer le tableau de la zone (décision
  enregistrée au journal d'audit) ;
- répondre aux deux contrôles, uniquement à partir d'un tableau confirmé et encore à jour. Toute règle citée est
  étiquetée `contractual` : un cahier des charges est un document contractuel pour l'investisseur qui le signe.

Il ne fait pas :

- appeler un modèle (génération, OCR ou autre) ; envoyer, notifier ou décider quoi que ce soit ;
- lire un document qui n'est pas dans le dossier configuré, ni suivre un lien ;
- lire les promoteurs ou les lots d'une personne : seuls les enregistrements de documents et l'existence des zones et
  des lots passent par `dalila_data.contract`.

## Les 25 cahiers des charges ne sont pas dans le dépôt

Les originaux ne sont pas versionnés. Pour les traiter, une personne :

1. place les fichiers dans un dossier et pointe `DALILA_ACTIVITIES_DOCUMENTS_DIR` vers lui (un chemin relatif part de la
   racine du dépôt) ;
2. lance, depuis `platform/`, pour chaque zone : `python -m modules.dalila_activities extract --zone N`
   (options : `--document-id ID` pour un seul document, `--documents-dir DIR` pour un autre dossier) ;
3. relit les lignes proposées (`GET /dalila/activities/zone?zone_code=N`), corrige ou rejette, puis confirme ;
4. **vérifie à la main quelques zones contre les documents** : c'est le reste du critère « Done when » de la demande,
   qui n'est pas fait tant que les vrais fichiers n'ont pas été traités.

`python -m modules.dalila_activities status --zone N` affiche un résumé en JSON (documents lus, lignes par état,
empreinte, confirmation en cours, pages non lues, statut du vocabulaire). `extract` écrit une ligne JSON par document
(résultat, pages, pages non lues, lignes proposées, phrases écartées par raison), sans nom de fichier ni texte. Code de
sortie : `0` opération réussie (sans garantir que toutes les pages sont lues), `1` un document a échoué, `2` refus ou usage (zone ou document inconnu, dossier non configuré).

## Noms de fichiers et formats

- Seul le **dernier composant** du nom enregistré pour le document est cherché, dans le dossier configuré
  (`invented/zone/spec.pdf` cherche `spec.pdf`). Un nom avec `..`, un antislash, un octet nul ou un chemin absolu est refusé
  (`unsafe_file_name`) ; un fichier absent donne `file_missing`.
- Si deux enregistrements de documents (toutes zones et tous types confondus) ont le même dernier composant, aucun n'est
  lu (`ambiguous_file_name`) : le fichier ne pourrait pas être rattaché à coup sûr.
- Formats lus : **PDF avec couche texte** (extraction dans un sous-processus borné en temps, mémoire, pages et caractères).
  Le JPEG est enregistré mais **non lu** tant qu'aucun moteur OCR n'existe ; une page de PDF sans couche texte
  (moins de `DALILA_ACTIVITIES_MIN_PAGE_CHARS` caractères hors espaces) reste aussi non lue. Les autres formats (par exemple
  `.doc`) sont refusés (`unsupported_format`) mais l'enregistrement du document reste visible.
- Autres refus : `content_mismatch` (l'extension ne correspond pas au contenu), `too_large`, `encrypted`, `extract_failed`,
  `extract_timeout`. Un document qui échoue n'arrête pas les suivants.
- Relire les mêmes octets ne crée ni page ni ligne (`already_read`, ou `restored` si une version plus récente avait pris
  la place) ; d'autres octets créent une nouvelle version, et les lignes de l'ancienne version ne sont plus courantes.

## Révision et confirmation

Les lignes proposées portent l'étiquette « à valider » (`state: pending`). Elles sont des brouillons : la phrase citée est
une tranche exacte de la page lue, jamais retapée. Un `dalila_admin` peut :

- ajouter une ligne (`POST /dalila/activities/rows`), la corriger (`/rows/edit`) ou la rejeter (`/rows/reject`) ; le code
  vérifie que la page existe, a été lue, appartient à un document courant de la zone et contient la phrase citée ;
- confirmer la zone (`POST /dalila/activities/zone/confirm`) avec l'empreinte reçue du tableau. Une empreinte périmée
  est refusée (`table_changed`). La confirmation est refusée aussi sans document lu, avec des lignes d'un document qui
  n'est plus courant, une activité hors vocabulaire, deux statuts contradictoires pour une activité, ou des pages ou
  documents non lus (sauf `accept_incomplete: true`, qui est alors enregistré dans la confirmation).

La confirmation s'écrit au journal d'audit (`dalila_activities.zone_table.confirmed`) avec la personne comme auteur et comme
validateur, les documents comme sources et des compteurs ; ni phrase ni texte de document n'y figure. Le rôle `afi_agent`
lit le tableau et les contrôles, mais ne peut rien modifier ni confirmer.

### Quand une confirmation n'est plus valable

Les contrôles répondent alors `not_confirmed` avec `reason: confirmation_stale` (et `stale_because`) si :

- un document cité n'est plus la version courante, ou un document courant de la zone a été lu **après** la confirmation
  (`document_changed`) ;
- le vocabulaire a changé (`vocabulary_changed`).

Sans confirmation, la réponse est `not_confirmed` avec `zone_not_confirmed`. Il faut relire et confirmer à nouveau.

## Les deux contrôles

`GET /dalila/activities/check?zone_code=N&activity=...` répond `allowed`, `forbidden`, `conditional` (avec les conditions),
`unknown` (`activity_not_in_vocabulary`, `ambiguous_activity`, `no_clause`, `conflicting_rows`) ou `not_confirmed`. Les
citations donnent document, version (empreinte du fichier), page et phrase.

`GET /dalila/activities/neighbour-check?zone_code=N&lot_id=L&activity=...` donne les règles de voisinage qui s'appliquent,
avec leurs citations. **Il répond `indéterminé` (`undetermined`)** pour la comparaison, parce qu'il n'existe pas de source
non personnelle de l'activité des lots voisins (`neighbours_unavailable`) ; les codes de nature des lots ne sont pas
interprétés (sens non documenté). La logique de comparaison (`incompatible`, `compatible`, `no_rule`) est construite et testée
avec une source simulée derrière le port `NeighbourSource`.

## Vocabulaire

`config/activities.yaml` est une **graine à confirmer** (`status: to_confirm`) : huit familles de secteurs industriels
tunisiens plus la logistique, avec les termes et les indices de statut. Ce n'est pas une nomenclature d'AFI. La liste
d'AFI la remplace **sans changement de code** : modifier ce fichier ou pointer `DALILA_ACTIVITIES_CONFIG_FILE` vers un
autre. Les identifiants sont des clés stables ; changer le fichier change son empreinte et rend périmées les confirmations
existantes. Le statut du vocabulaire au moment de la confirmation est enregistré avec elle.

Le fichier configuré est relu à chaque opération, sans cache fondé sur ses métadonnées. Un fichier absent, invalide,
illisible ou trop volumineux provoque un refus et une santé dégradée, sans réutiliser l'ancien vocabulaire. Seul le
contenu canonique compte : un commentaire ne rend pas une confirmation périmée. La comparaison porte sur le contenu
courant : restaurer A après A → B → A peut réactiver une confirmation de A. Un changement immédiatement après une
lecture peut être vu à l'opération suivante. Le chemin configuré lui-même reste fixé pour la durée du processus.

## Limites connues

- **Indices en français seulement** ; aucun indice arabe n'est écrit.
- Les indices sont des préfixes : « permis » peut faire lire « permis de construire » comme une activité autorisée. Une
  personne valide chaque ligne, c'est la protection prévue.
- Une phrase citée est comparée à la page avec les **espaces normalisés seulement** (pas de casse, d'accents ni de
  normalisation Unicode) : collez les citations depuis le document, ne les retapez pas.
- Les phrases sans indice de statut, ou avec indices contradictoires, sont écartées et comptées dans le rapport, pas
  proposées. Une clause qui s'étend sur deux pages n'est pas rassemblée.
- Pas de moteur OCR : JPEG et pages scannées restent non lus, et la confirmation de la zone le signale.
- Les codes de nature des lots ne sont pas interprétés.

## Réglages (`DALILA_ACTIVITIES_*`, voir `.env.example`)

`STORE` (`db` ou `memory`, pour les tests), `DOCUMENTS_DIR`, `CONFIG_FILE`, `MAX_PDF_BYTES`, `MAX_PDF_PAGES`,
`MAX_TEXT_CHARS`, `EXTRACT_TIMEOUT_S`, `PDF_MEMORY_MB`, `MIN_PAGE_CHARS`. Une valeur vide veut dire « non défini ».

## Suites prévues (autres demandes)

- F1. Une source non personnelle de l'activité des lots voisins, dès que l'AFI en documente une.
- F2. Un moteur OCR pour les pages scannées et les JPEG, appelé par `inference` par nom de tâche (il manque une opération
  d'inférence qui prend une image).
- F3. Des lignes proposées par un modèle de décision pour les phrases que les motifs écartent.
- F4. Traiter les vrais cahiers des charges et vérifier les zones de démonstration à la main.

## Traitement réel et vérification humaine

Avant traitement, obtenir de l'AFI la liste des 25 documents, les zones de démonstration et leur correspondance avec
les enregistrements `cahier_charges`. Conserver originaux et inventaire hors Git. Dans un environnement non productif,
vérifier les noms finaux uniques, chemins et formats, puis lancer `extract --zone N` et `status --zone N` depuis
`platform/`. Rapprocher les documents attendus, versions, pages lues et non lues et phrases écartées ; un code 0 ne
garantit pas que toutes les pages sont lues. Ne pas masquer les écarts par `accept_incomplete`.

Un `dalila_admin` humain compare chaque page et clause pertinente des zones de démonstration avec le tableau : omissions,
statuts, conditions, voisinage, pages et citations exactes. Il corrige ou rejette les propositions et confirme lui-même
l'empreinte relue. Consigner hors dépôt l'identité, la date, les versions, les pages, les écarts et la référence d'audit.
Vérifier aussi les contrôles cités, l'indétermination sans activité voisine et `no_rule`, qui ne prouve pas la compatibilité.
La relecture des mêmes octets ne réextrait pas les pages : une éventuelle réextraction exige une procédure distincte qui
préserve citations et confirmations. Le seuil actuel de 20 caractères conserve les pages de 19 caractères non lues sans OCR.
