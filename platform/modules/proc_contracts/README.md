# proc_contracts : appels d'offres, plan annuel, étapes, alertes

Suivi des appels d'offres de l'AFI (lots, plan annuel, étapes confirmées par une personne, alertes J60 / J90 / J120).

## Les neuf phases du cahier des charges (#68)

Le suivi couvre la chaîne d'attribution (`STEPS`, sept étapes, inchangées : `proc_or` en dépend). Les phases qui n'avaient
aucune table ont chacune la leur, en ajout seul, qu'une nouvelle importation du suivi ne touche jamais :

- ici, avant l'attribution : `bids` (offres reçues sur un lot) et `committee_sessions` (séances des organes), par
  `record_bid`, `list_bids`, `record_committee_session`, `list_committee_sessions` ;
- dans `proc_execution` : marché signé, ordres de service, décomptes, avenants, réceptions, garanties, règlement définitif.

`contract.SPEC_PHASES` liste les neuf, `contract.phase_tables()` donne la table de chacune de celles d'ici.

Règles : rien ne s'écrit sans `confirmed=True` d'une personne nommée (BF18), ni avec une date future ; une offre se reçoit
au plus tard le jour de l'ouverture des plis. Une offre est **confidentielle** : `bidder_ref` est un code opaque (jamais
un nom, un CIN ou un RNE), et aucun agent, assistant, `insights` ou `inference` ne lit `list_bids` (test de garde). L'entrée
d'audit d'une offre ne contient ni le code ni le montant. Aucune route ni écran : voir #56.

## Délais d'exécution (art. 101 à 104)

Un fait d'exécution enregistré par une personne (`execution_event` : `delivery`, `statement_accepted`, `payment_refused`,
`file_regularized`, `payment_ordered`, `payment_order_received`, `payment_made`, `settlement_received`,
`settlement_reviewed`, ou une réception, un décompte) démarre les délais du catalogue dont c'est le déclencheur
(`proc_rules.rules_for_trigger`). Le calcul est pur (`execution_deadlines`) : la date vient de `deadline_for`, rien n'est
stocké, `ContractRecord.deadlines` les montre.

Table de clôture (`CLOSERS`, à confirmer) : acceptation du décompte, par `statement_accepted` ou `payment_refused` ;
réception des fournitures, par une réception ; refus de paiement (fenêtre), par `payment_refused` ; ordonnancement, par
`payment_ordered` ; paiement du comptable, par `payment_made` ; décompte définitif, par le décompte final ; examen, par
`settlement_reviewed`.

Alertes : `execution_alerts` lève un rappel, une échéance, un retard ou une escalade tant que le délai est ouvert (une
fenêtre n'alerte qu'ouverte), même sur un lot signé. La clé d'alerte porte `:e<entrée>` (`contract.alert_key`), les clés
des jalons d'AO ne changent pas. Les sept règles restent `to_confirm` : chaque alerte dit « à confirmer » et n'affiche ni
article ni version tant que `rassed confirm-rule` n'a pas confirmé la règle. Aucune route ajoutée ; rien n'est ordonné,
payé ni notifié sans une personne.
