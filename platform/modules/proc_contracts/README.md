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
