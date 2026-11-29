# Plan #165 : projet de mise en demeure depuis l'analyse d'exécution

Base : `main` à `311ac5c`. Les bloquants #159 (analyse d'exécution) et #160 (`proc_drafts_0004`) sont fusionnés.
Le « D1 » de #159 n'a jamais été rédigé : ce document sert de spécification.

## Périmètre

Un nouveau type de brouillon `formal_notice` (« mise en demeure ») dans `proc_drafts`, rempli par le code à partir de
`analyse_contract(ref, as_of)` : temps consommé, avancement, écart, retard projeté, pénalité plafonnée (indicative),
recommandations étiquetées. Marqué « projet à valider », Word construit par le code, une entrée d'audit à la création,
créé uniquement sur demande explicite (`POST`). Rien n'est envoyé, signé ni retenu.

## Décisions

| # | Décision | Pourquoi |
|---|---|---|
| D1 | Une lettre se construit **depuis un marché d'exemple uniquement**. Les chiffres saisis (`POST /execution/analysis`) ne produisent jamais de brouillon. | Sans marché, ni titulaire, ni montant, ni cible : une mise en demeure sans destinataire n'a pas de sens. |
| D2 | **Règle d'éligibilité (interne) :** marché **non livré** ET (`status` ∈ {`significant_delay`, `critical`} OU `contractual_late`). Sinon refus avec un motif en français (HTTP 409). | Exiger la recommandation `formal_notice` refuserait le cas 40 % / 65 % (écart 25 = retard significatif). Sans règle, un marché dans les temps recevrait une mise en demeure. |
| D3 | La lettre dit si l'analyse **recommande** une mise en demeure (`recommended`). Sinon : « préparé à la demande d'une personne ; l'analyse recommande d'abord un planning de rattrapage ». | Étiquetage honnête ; la personne décide (BF18). |
| D4 | Cible : `contract:{ref}:{as_of ISO}:{empreinte(faits)}`, empreinte calculée sur les faits seuls (sans le texte). | Même correctif que #160 : faits changés = nouveau brouillon et nouvelle entrée d'audit ; faits inchangés = le brouillon en attente est renvoyé. |
| D5 | `fingerprint` devient public via `proc_drafts/contract.py` et délègue à `synthesis.fingerprint`. | import-linter : `proc_execution` n'importe que `proc_drafts.contract`. Une seule définition. |
| D6 | Base : « clauses du marché (contractuel). Seuils d'analyse internes, à valider par l'AFI. » **Aucun article du décret n'est cité.** | « Mise en demeure » est absente du corpus juridique et du catalogue de règles : inventer un article violerait la règle de citation. |
| D7 | Le délai de réponse laissé au titulaire est un **blanc** dans le Word (`BLANK`). | Une échéance vient du code ou d'une personne ; aucune règle n'existe, on ne devine pas. |
| D8 | La pénalité est **indicative** : « À titre indicatif, si le retard projeté se confirmait… » ; « Ce courrier n'opère aucune retenue. » Jamais « sera retenu ». | Le retard est projeté, pas compté. |
| D9 | Pas de bouton web dans ce ticket. Création par `POST` explicite ; l'écran du portail de confiance liste, ouvre, modifie, valide et télécharge déjà tout type de brouillon. | Demande explicite uniquement. Un bouton peut suivre dans un ticket séparé. |

## Unités, dans l'ordre

- U0 : ce plan.
- U1 : `proc_drafts` : type `formal_notice`, migration `proc_drafts_0005`, contrainte SQL, rendu Word.
- U2 : `proc_execution` : règle d'éligibilité et `formal_notice(ref)`.
- U3 : route `POST /execution/contracts/{ref}/formal-notice` et accès (`DRAFT_EDITORS`).
- U4 : miroir web (`DRAFT_KINDS`, `EDITABLE_FIELDS`, libellés fr/ar). Aucun nouvel écran.

## Règle d'éligibilité et bornes

| Cas (avancement / temps) | Résultat | Recommandé par l'analyse |
|---|---|---|
| 55 / 65 (écart 10) | refusé (à surveiller, pas en retard) | non |
| 54,9 / 65 (écart 10,1) | autorisé | non |
| 40 / 65 (écart 25) | autorisé | non |
| 39,9 / 65 (écart 25,1) | autorisé | oui |
| 0 / 1 | autorisé (critique) | oui |
| 99 / 100 (en retard contractuel) | autorisé | oui |
| 65 / 65, avancement 100 % | refusé | n/a |
| livré (même critique) | refusé : préparer le courrier de pénalités | n/a |

## Ce que les règles d'or interdisent ici

- Aucun appel à un modèle : pas d'import `inference` dans `proc_drafts` ni `proc_execution`.
- Aucun nouveau calcul de pénalité : la seule source est `analysis.exposure` (`rules.late_penalty`, plafond 5 %).
- Rien n'est envoyé, signé, notifié ni retenu ; aucune création automatique (agent, écran, Celery, GET).
- Pas de citation juridique inventée ; pas de nom réel (« Titulaire du marché S-0x ») ; tout est « simulé ».

## Hors périmètre (à proposer à l'équipe)

- Un bouton « Préparer une mise en demeure » sur `/rassed/execution`.
- Un marché d'exemple exactement à 40 % / 65 % pour la démo du jury.
- Même défaut de péremption pour `penalty_letter` (cible `contract:{ref}`).

Le cas saisi 40 % / 65 % ne produit toujours **aucune lettre** (D1) ; un marché d'exemple à cet écart produit une lettre
« non recommandée par l'analyse ».
