# proc_execution : exécution et pénalités de retard (données d'exemple, « simulé »)

## Données d'exemple (#57)

L'AFI n'a fourni ni dates de livraison, ni paiements, ni taux de pénalité. Le fichier
`sample_contracts.yaml` contient donc six marchés **inventés par l'équipe** :

- dates contractuelles, dates de livraison, jours de suspension ;
- taux journalier de pénalité (tel qu'un CCAP l'écrirait, ex. `1/1000`) ;
- paiements au titulaire (avance, décomptes), montants hors TVA.

Règles vérifiées au chargement (`service.parse_sample`, tests dans `tests/test_service.py`) :

- chaque marché et chaque paiement porte `label: simulé`, sinon le fichier est refusé ;
- les paiements sont dans l'ordre des dates et leur total ne dépasse pas le montant du marché ;
- un paiement daté après le jour de calcul n'est pas encore compté.

Ces données restent dans le module, séparées des données réelles de l'AFI (`data/rassed/`), et
`data/rassed/raw/` n'est jamais modifié. Tout résultat construit dessus est étiqueté « simulé ».

## Pénalités de retard (#58)

- Jours de retard = jours calendaires entre l'échéance et la livraison (ou le jour de calcul tant que
  rien n'est livré), moins les suspensions ; jamais négatif.
- Pénalité = montant HT × taux journalier × jours de retard, **plafonnée à 5 %** du montant
  (règle `late_penalty` de `proc_rules`, calculée par le code, jamais par le modèle).
- Exposition = somme des pénalités du jour, avec le montant déjà payé, le reste à payer et la part
  des pénalités qui dépasse le reste à payer (non retenable sur les paiements restants).
- La date de livraison réelle est saisie et confirmée par une personne (BF18).
- Le courrier de pénalités est préparé dans `proc_drafts` comme « projet à valider » : rien n'est
  envoyé, signé ni retenu depuis Rassed.

## Analyse de l'exécution (#159)

`contract.analyse` (chiffres saisis) et `contract.analyse_contract` (marché d'exemple) comparent
l'avancement physique au délai consommé. Tout est calculé par le code, en arithmétique exacte :

- délai consommé : saisi, ou calculé depuis l'ordre de service, la durée contractuelle et le jour,
  moins les suspensions validées (document daté et validateur, comptées par `proc_rules`) ;
- écart = délai − avancement (points), indice = avancement ÷ délai, durée projetée = délai ÷
  avancement × durée contractuelle ;
- retard projeté arrondi à l'entier **inférieur** (aucun jour de pénalité inventé), pénalité par la
  règle plafonnée `late_penalty` (5 %), ou « montant non calculable » avec les données manquantes ;
- statut selon des seuils **internes, à valider par l'AFI** : dans les temps (avancement ≥ délai),
  à surveiller (écart ≤ 10 points), retard significatif (≤ 25), critique (> 25, ou aucun avancement
  alors que le délai court) ;
- pistes tirées d'un catalogue fixe, étiquetées « recommandation » : ce ne sont pas des décisions.

Routes : `POST /execution/analysis`, `GET /execution/contracts/{ref}/analysis`. Écran :
`/rassed/execution` (français et arabe).

## Les sept phases après l'attribution (#68)

Avec les offres et les séances de commission (`proc_contracts`), elles forment les neuf phases du cahier des charges
(`proc_contracts.contract.SPEC_PHASES`). Chaque phase a sa table en ajout seul (migration `proc_execution_0003`) et son
modèle typé dans `contract.py` : marché signé (`signed_contracts`), ordres de service, décomptes, avenants, réceptions,
garanties, règlement définitif (`final_settlements`). `record_phase` enregistre, `phase_history` relit (du plus ancien au
plus récent), `phase_tables` donne la table de chaque phase.

Règles, toutes en code (aucun modèle) et chacune testée à sa limite :

- rien ne s'écrit sans `confirmed: true` d'une personne nommée (BF18), ni avec une date future ; le marché doit exister
  (exemple « simulé » ou marché signé enregistré) ; un marché signé a une référence nouvelle ;
- ordres de service : démarrage, puis arrêt et reprise à tour de rôle, sans date qui recule ;
- décomptes : paiement après le dépôt, un seul décompte final, total des décomptes au plus égal au montant du marché plus
  les avenants (contrôle **interne**, arithmétique, pas une règle légale) ;
- avenants : montant ou délai non nuls, jamais avant la signature du marché enregistré ; **aucun plafond légal** n'est
  appliqué (il n'est pas dans `rules_draft.yaml`) ;
- réceptions : provisoire puis définitive, chacune une fois ; garanties : une ligne de mainlevée suppose une garantie du
  même type émise ; règlement définitif : après la réception définitive, une seule fois, pénalités retenues jamais négatives.

Hors périmètre : routes et écrans (#56), délais des articles 101 à 104 (R2-02), lecture de ces phases par les lignes de
pénalités (elles lisent encore `start` / `delivered` du fichier d'exemple).
