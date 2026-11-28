# dalila_sources : lecteur de sources de Dalila, avec barrière anti-injection

Le module lit une liste fermée de pages web et de PDF publics, les passe par une barrière de code qui repère les
consignes adressées à un modèle, retire les données personnelles, puis les indexe dans la collection de recherche
`dalila_sources` du module `retrieval`. Il ne génère aucun texte et n'appelle aucun modèle de génération.

> Une page lue est une donnée, jamais une instruction : rien de ce qui est récupéré n'est exécuté, suivi ni obéi, et
> rien de ce qui est récupéré n'est écrit dans un journal, un message d'erreur ou un rapport.

## Ce que fait le lecteur

- Il ne lit que les sources du fichier de configuration (voir plus bas). Il ne suit aucun lien, n'exécute aucun script
  et ne demande ni images, ni cadres, ni feuilles de style, ni redirection `<meta refresh>` : seules les adresses
  configurées et leurs redirections HTTP sont demandées.
- Il tourne une fois par jour à 05:00, heure `Africa/Tunis` (tâche planifiée du worker, déclencheur `schedule`), et à la
  demande avec la commande ci-dessous (déclencheur `manual`). Un seul passage à la fois : un passage lancé pendant qu'un
  autre tourne est enregistré `skipped` (`run_in_progress`) et ne lit rien.
- Chaque passage a deux phases : lire et filtrer chaque source, puis réconcilier ce que la recherche contient (indexer,
  retirer). La seconde phase tourne aussi quand une source n'a pas changé, quand sa lecture a échoué et quand le fichier
  est invalide.

```
cd platform
python -m modules.dalila_sources run
```

La commande affiche le rapport du passage en JSON sur la sortie standard : des compteurs, des identifiants de source,
des résultats et des codes de raison, jamais de texte ni d'adresse lus. Code de sortie : `0` passage terminé
(`completed`), `1` passage échoué ou ignoré (`failed`, `skipped`) ou erreur inattendue (le nom de la classe seul est
écrit sur la sortie d'erreur), `2` arguments invalides (seul `run` est accepté).

## Fichier de configuration

Le fichier est la liste complète des sources : une source absente du fichier n'est pas lue, est marquée inactive et son
texte est retiré de la recherche. Il se désigne par `DALILA_SOURCES_FILE` (chemin absolu, ou relatif à la racine du
dépôt). Sans valeur, la liste est vide. Modèle : `sources.example.yaml`.

```yaml
version: 1
sources:
  - id: exemple-page
    url: https://www.example.org/marches/guide
    kind: html
    title: Page d'exemple sur les marches
    level: public
  - id: exemple-decret
    url: https://www.example.org/textes/decret.pdf
    kind: pdf
    title: Decret d'exemple
```

Validation : le fichier entier est refusé si une seule chose est fausse. Contrôles : taille au plus 1 Mio, YAML
lisible en UTF-8, seules les clés `version` (valeur `1`) et `sources`, un identifiant en minuscules, chiffres, `_` et
`-` (64 caractères au plus), une adresse `http` ou `https` de 2000 caractères au plus avec un hôte, port 80 ou 443,
sans identifiant de connexion, `kind` valant `html` ou `pdf`, un titre de 1 à 200 caractères, `level` valant `public`
(défaut) ou `internal`, aucun identifiant ni aucune adresse en double. Aucune résolution DNS à ce stade. Un fichier
invalide fait échouer le passage avec l'erreur `config_invalid` : rien n'est lu, créé ni retiré, sauf que les retraits
déjà en attente sont retentés. Le message ne porte que le code du problème et la position de l'entrée.

## Adresses, limites de lecture

- Seules les adresses mondialement routables sont jointes : une adresse privée, de boucle locale, de lien local
  (dont les métadonnées d'un nuage), réservée, multicast ou de partage (`100.64.0.0/10`) est refusée, y compris
  quand elle est écrite sous une forme codée (`2130706433`, `0x7f.1`, IPv4 inscrite dans une adresse IPv6, NAT64, 6to4).
  Un hôte est résolu une fois par étape ; si une seule des réponses est refusée, l'étape est refusée, et la connexion
  se fait seulement vers une adresse de cette réponse vérifiée.
- Redirections : 3 au plus (`DALILA_SOURCES_MAX_REDIRECTS`), chacune revérifiée comme une adresse neuve, le passage de
  https à http est refusé.
- Taille : en-tête 64 Kio, corps 5 Mio pour une page et 25 Mio pour un PDF (après décompression), texte visible
  1 000 000 de caractères, PDF 500 pages au plus. Une taille annoncée trop grande est refusée avant la lecture.
- Durée : 10 s pour se connecter, 20 s sans réception, 60 s au total par lecture (résolution, connexions, redirections
  et corps compris), 60 s pour l'extraction d'un PDF (processus séparé, tué à l'échéance, mémoire limitée à 1024 Mio).
- Types acceptés : `text/html` et `application/xhtml+xml` pour `html` ; `application/pdf` (ou `application/octet-stream`
  commençant par `%PDF-`) pour `pdf`. Tout statut HTTP autre que 200 après redirections est un échec.
- Pas d'OCR : un PDF sans texte est `no_text`. Le fichier `robots.txt` n'est pas lu ; les lectures sont séquentielles
  avec un agent utilisateur fixe.

Les valeurs se règlent par les variables `DALILA_SOURCES_*` de `.env.example`.

## La barrière anti-injection

- C'est du code (`gate.py`), pas un modèle : motifs bornés, sans appel externe.
- Elle lit le texte visible, qui serait indexé, et le document entier tel que reçu : toute la page décodée avec ses
  attributs, commentaires, `<template>`, scripts et styles (et sa copie dont les entités sont décodées), ou pour un
  PDF le texte de chaque page et chaque champ de métadonnées. Elle passe à chaque lecture réussie, même si la page n'a
  pas changé.
- Elle reconnaît des formulations en français, en anglais et en arabe, en neutralisant les caractères invisibles, les
  accents, les lettres de forme voisine (cyrillique, grec) et les variantes de lettres arabes. Familles : `override`,
  `role_change`, `model_address`, `prompt_marker`, `prompt_leak`, `exfiltration`, `tool_call`, `invisible_chars`.
- Coût accepté : plus de pages signalées à relire (les scripts et les styles sont inspectés, les faux positifs
  augmentent) plutôt qu'une consigne qui passe.

Ce qu'elle n'attrape pas : une charge encodée (base64, pourcentage), une reformulation hors des formulations listées,
une autre langue que le français, l'anglais et l'arabe. La barrière est une première ligne : l'enveloppe « données »
posée par `guards` au moment de l'appel d'un modèle reste la seconde.

## Une page signalée n'atteint jamais la recherche

Une version de page signalée (`flagged`) ou rejetée (`rejected`) n'est pas indexée, et le texte déjà indexé de la
source est retiré. Seul un `dalila_admin` peut la débloquer, depuis ces routes (rôle `dalila_admin` seul) :

| Méthode | Route | Rôle |
| --- | --- | --- |
| GET | `/dalila/sources` | Sources, état de la recherche, dernier résultat |
| GET | `/dalila/sources/runs` | Rapports des passages |
| GET | `/dalila/sources/documents?state=` | Documents (par défaut ceux à relire, `flagged`) |
| GET | `/dalila/sources/documents/{id}` | Texte visible, texte source, constats, décisions |
| POST | `/dalila/sources/documents/{id}/decision` | `{decision}` valant `confirmed` ou `rejected` |

- La décision est faite par une personne : l'identifiant de la personne connectée est repris de la session, jamais du
  corps de la requête. Elle n'est enregistrée qu'avec une entrée du journal d'audit
  (`dalila_sources.document.confirmed` ou `.rejected`, acteur = la personne, avec validation : qui, quand, décision) ;
  si l'écriture d'audit ou la validation de la base échoue, rien n'est enregistré (`DecisionNotRecorded`).
- Une confirmation couvre les codes de constat de cette version. Si une lecture ultérieure du même document est
  signalée pour un code que la confirmation ne couvrait pas, le tour de relecture (`review_round`) augmente et une
  nouvelle décision est demandée. Un document rejeté reste exclu même s'il devient propre.
- Une décision n'est acceptée que pour un document signalé, courant, d'une source active, non encore décidé à ce tour
  (sinon `409` : `already_decided`, `not_flagged`, `superseded`, `inactive`).
- Après une confirmation, l'indexation se fait sous le verrou du passage, après un nouveau contrôle. Si un passage
  tourne, elle est reportée (`deferred`) et ce passage s'en charge. Un échec d'indexation après l'enregistrement
  donne `indexed: false` et un statut HTTP 200, jamais une erreur serveur.

## Données personnelles

Avant toute indexation, le texte et le titre passent par `guards.redact_personal_data` (schéma
`guards.redact_personal_data/2`) : téléphone, CIN, RNE, courriel et nom précédé d'une civilité sont remplacés par des
marqueurs. Le texte est coupé seulement aux sauts de paragraphe, en morceaux de 200 000 caractères au plus, et une
fenêtre de 1024 caractères de chaque côté de chaque coupure est revérifiée. Si un retrait y est signalé, si un
paragraphe dépasse 200 000 caractères ou si `guards` échoue, rien n'est indexé pour la source (`redaction_unsafe`,
rejoué seulement quand le contenu change ; `redaction_failed`, rejoué à chaque passage).

Limites, celles de `guards` : un nom sans civilité n'est pas vu ; un identifiant écrit de façon inhabituelle (chiffres
en lettres, date, espacement inhabituel) peut passer ; les formats sont à confirmer avec l'AFI. Les numéros de téléphone
et courriels de bureau sont aussi remplacés par des marqueurs : la recherche ne les contient pas. Un texte de plus de
200 000 caractères sans saut de paragraphe n'est jamais indexé. La personne qui relit voit le texte d'origine, stocké
dans le schéma du module et jamais envoyé à un modèle ; la recherche ne contient que le texte rédigé.

## Retraits et changement d'adresse

- Un retrait est un état (`withdrawal_pending`) inscrit dans la même transaction que le changement qui le provoque
  (version signalée, rejetée, sans texte, source retirée du fichier, adresse changée). Il est retenté à chaque passage,
  avant toute indexation, jusqu'à ce que la recherche confirme la suppression (`absent`).
- Une source dont l'adresse change dans le fichier est retirée de la recherche, son document courant est effacé et
  rien n'est indexé sous la nouvelle adresse tant qu'elle n'a pas été lue et filtrée. Un document est identifié par
  `(source, adresse lue, empreinte du corps)` : les mêmes octets servis depuis la nouvelle adresse sont un nouveau
  document, filtré et relu à part. Les passages, citations et empreintes d'indexation utilisent l'adresse courante.
- Un échec passager (réseau, délai, statut HTTP, taille, extraction) garde le document courant, donc le texte déjà
  indexé, sauf si l'adresse a changé. Un échec d'indexation retire l'ancien texte et sera rejoué au passage suivant.
  Rien d'autre que le texte voulu n'est conservé par la recherche.

## Lire un rapport de passage

Le rapport (commande ou `GET /dalila/sources/runs`) contient `status`, `error`, `started_at`, `finished_at`, `counts`
et un élément par source.

- `status` : `completed`, `failed` (avec `error` : `config_invalid`, `store_failed`) ou `skipped` (`run_in_progress`).
  Un passage non terminé (processus tué) reste visible comme `failed` sans `finished_at`.
- Résultat d'une source (`outcome`) : `fetched` (nouvelle version lue), `unchanged`, `flagged`, `no_text`, `failed`,
  `retired` ; une source non lue pendant ce passage (retrait retenté sur un fichier invalide, source retirée encore en
  attente) a un résultat vide.
- `reason` (échec) : `invalid_url`, `scheme_refused`, `port_refused`, `non_canonical_ip`, `address_refused`,
  `dns_failed`, `connect_failed`, `tls_failed`, `timeout`, `deadline`, `too_large`, `too_many_redirects`,
  `redirect_refused`, `http_status` (avec le code), `content_type`, `encoding`, `extract_failed`, `extract_timeout`,
  `internal`.
- `retrieval` (action sur la recherche) : `none`, `indexed`, `withdrawn`, `index_failed`, `withdrawal_failed`,
  `redaction_failed`, `redaction_unsafe`.
- `counts` : une clé `outcome_<résultat>` par résultat (`outcome_fetched`, `outcome_failed`, ...), `no_outcome` pour les
  sources sans résultat, et `retrieval_<action>` (`retrieval_indexed`, ...). Chaque source compte une fois dans une clé
  de résultat et une fois dans une clé de recherche.
- Signaux à surveiller : `config_invalid`, une source qui reste `withdrawal_pending`, `consecutive_failures` qui
  monte, `GET /health/dalila_sources` à `down`.

## Limites connues

- Pas d'OCR ; `robots.txt` n'est pas lu.
- Le lecteur reprend le schéma du transport du module `inference` au lieu de le partager.
- La détection de données personnelles est celle de `guards` (voir ci-dessus).
- Une page dont les octets changent à chaque lecture et que la barrière signale demande une relecture à chaque fois.
- Un document est gardé par version de corps reçue ; aucune règle de conservation pour l'instant.
- **Reste à faire par une personne** : un passage réel contre les vrais sites de l'AFI (`DALILA_SOURCES_FILE`, puis
  `python -m kernel.migrations upgrade`, puis la commande ci-dessus). Les tests n'ouvrent aucune connexion réseau.
