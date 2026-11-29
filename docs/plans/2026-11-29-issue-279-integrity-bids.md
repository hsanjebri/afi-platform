# Plan — #279 Rassed : contrôles d'intégrité alimentés par le magasin d'offres

## Prérequis

Le code des contrôles d'intégrité (`integrity.py`, `OfferCount`, `OfferAmounts`,
`offer_count_unknown`, la page intégrité) ne vit pas sur `main` : il est apporté par la PR
**#289** (tête `0d626565`, `CONFLICTING`). Ce travail a donc commencé par fusionner #289
dans la branche #279 (deux conflits résolus : champs `Alert` et comptage des alertes
d'échéance dans `sync_alerts`).

Aucune nouvelle migration n'est nécessaire : `proc_contracts_0008_integrity_alerts`
vient de #289 et `proc_contracts_0006_bids_sessions` est déjà sur `main`. Le magasin
`bids` est append-only, une ligne par offre confirmée par une personne ; il n'existe
aucun marqueur « offres comptées, zéro reçue ».

## Décisions de conception

1. **Zéro ligne d'offre ≠ zéro offre.** `offers_received = None` (donc
   `offer_count_unknown`) dès que le lot n'a aucune ligne, même ouvert. Le magasin ne
   sait pas distinguer « aucune offre reçue » de « offres pas encore saisies » : on ne
   fabrique pas un 0. Un lot réellement infructueux reste `offer_count_unknown`.
2. **Comptage partiel.** Une seule offre saisie sur trois déclenche un faux signal
   « une seule offre ». Le signal porte le drapeau `offer_count_to_confirm`, affiché sur
   la page ; il reste « à examiner », jamais une accusation.
3. **Plus de repli sur le montant du marché.** Le contrôle « offre anormalement basse »
   ne compare plus la somme des montants signés : `offers` vient uniquement des
   `amount_tnd` des offres du lot, et `offer_source="bids"` est toujours posé. Sans offre
   chiffrée → `no_offer_amount`.
4. **Un sujet par lot, pas par appel d'offres.** `OfferAmounts.subject_id` devient
   `lot.id`, `ref_kind="lot"`, `n=lot.n` ; `offers` = montants des offres de ce lot.
   L'estimation de plan est portée par l'appel d'offres : on ne l'utilise que si l'appel
   n'a **qu'un seul lot**. Sur un appel multi-lots, l'estimation n'est pas ventilable
   sans l'inventer → raison explicite `estimate_not_per_lot`, pas de comparaison
   approximative qui produirait de faux positifs.
5. **Montants sur la page interne : conservés.** La règle d'or interdit les offres
   confidentielles vers un modèle externe, pas vers l'écran interne où un humain
   instruit le signal. En revanche aucun `bidder_ref`, nom, CIN, RNE ni montant dans les
   entrées anonymes, `evidence`, `message` ou le texte Telegram.
6. **N lectures `list_bids`** (une par lot) : acceptable pour un run nocturne ; pas de
   nouvelle méthode batch, surface publique inchangée.

## Contrat typé

Aucune fonction publique de `contract.py` n'est ajoutée ou modifiée.
`integrity_run(as_of: date, repo: Repository) -> IntegrityRun` reste l'entrée.
Signatures internes modifiées :

- `_single(lots: list[TenderLot], repo: Repository) -> tuple[IntegrityCheck, IntegrityCoverage]`
- `_low(lots: list[TenderLot], plan: list[PlanItem], repo: Repository) -> tuple[IntegrityCheck, IntegrityCoverage]`

Modèle modifié (une seule valeur) :

- `proc_rules.integrity.Reason` : ajout de `"estimate_not_per_lot"`.

---

## Unité 1 — `proc_rules` : nouvelle raison de non-évaluation

**Fichiers**
- `platform/modules/proc_rules/integrity.py` : `Reason += "estimate_not_per_lot"`.
- `platform/modules/proc_rules/README.md` : la raison dans la liste.
- `platform/modules/proc_rules/tests/test_integrity_rules.py`.

**Tests** : `test_estimate_not_per_lot_is_a_valid_reason` (la valeur se valide ; une
raison inventée lève `ValidationError`).

**VALIDATE**
```
cd platform && python -m pytest modules/proc_rules/tests/test_integrity_rules.py -x -q
```

---

## Unité 2 — `proc_contracts` : alimenter les deux contrôles depuis `bids`

**Fichiers**
- `platform/modules/proc_contracts/integrity.py`
- `platform/modules/proc_contracts/tests/test_integrity_run.py` (adapter)
- `platform/modules/proc_contracts/tests/test_integrity_bids_single.py` (nouveau)
- `platform/modules/proc_contracts/tests/test_integrity_bids_low.py` (nouveau)

**Algorithme**

`_single` : pour chaque lot ouvert, `bids = repo.list_bids(lot.id)` ;
`offers_received = len(bids) if bids else None`. Les signaux `single` portent le drapeau
`offer_count_to_confirm`.

`_low` : regrouper les lots par `lot.n` ; ne considérer que les `report.tenders` triés
par `n` dont le groupe n'est pas vide. `estimate` seulement si le lien de plan est
`confirmed`, `decided_by_person` et `plan_n is not None`. Si l'estimation est partagée
par plusieurs marchés (`carried > 1`) → `estimate_not_per_lot` n'est pas la raison :
`estimate_shared`. Sinon, groupe de plus d'un lot → `estimate_not_per_lot`. Pour chaque
lot : lot infructueux → `lot_unsuccessful` ; sinon `offers` = `amount_tnd` non nuls des
offres du lot. `OfferAmounts(subject_id=lot.id, n=lot.n, ref_kind="lot", estimate=…,
offers=…, offer_source="bids")`.

**Tests** (seuils inventés : estimation 100 000 TND, ratio 0,80 → limite 80 000) :
comptage (0, 1, 2 offres ; nature non concurrentielle ; drapeau et absence d'identité) et
offres basses (sous la limite, pile à la limite, un millime sous, sans montant,
plusieurs offres, montant signé au-dessus, multi-lots `estimate_not_per_lot`, texte
Telegram sans montant ni `bidder_ref`).

**VALIDATE**
```
cd platform && python -m pytest modules/proc_contracts/tests/test_integrity_bids_single.py \
  modules/proc_contracts/tests/test_integrity_bids_low.py modules/proc_contracts/tests/test_integrity_run.py \
  modules/proc_contracts/tests/test_integrity_notify.py modules/proc_contracts/tests/test_integrity_store.py \
  modules/proc_contracts/tests/test_bids_confidential_guard.py modules/proc_contracts/tests/test_bids.py \
  app/tests/test_api_integrity.py -x -q
```

---

## Unité 3 — `web` : libellés des deux nouvelles valeurs

- `web/lib/integrity.ts` : `NOT_EVALUATED_REASONS += "estimate_not_per_lot"` ;
  `INTEGRITY_FLAGS += "offer_count_to_confirm"`.
- `web/messages/fr.json` : « estimation non ventilée par lot » ;
  « nombre d'offres à confirmer ».
- `web/messages/ar.json` : « تقدير غير موزَّع حسب الحصة » ;
  « عدد العروض يتطلّب تأكيدًا ».
- `web/tests/integrity.test.ts` : 12 → 13 raisons.

**VALIDATE**
```
cd web && npm test -- tests/integrity.test.ts
```

---

## Ordre de livraison

1. `proc_rules` (la Literal avant son usage par `_swap`), plan joint.
2. `proc_contracts` (cœur du changement).
3. `web` (libellés).

## Ce que les règles d'or interdisent ici

- Aucun `bidder_ref`, nom, CIN, RNE, titre ni estimation inventée dans une entrée
  `_Anonymous` (`extra="forbid"`).
- Aucun appel modèle ni réseau dans le chemin d'intégrité
  (`test_integrity_builder_imports_no_model`, `test_bids_confidential_guard.py`).
- Aucun chiffre produit par un LLM : seuils, ratios, comptages et montants calculés par
  le code ; le texte Telegram ne reprend jamais `evidence` ni `message`.
- Aucune action humaine automatisée (BF18) : le signal reste à examiner.
- Tests sur données synthétiques uniquement ; aucune modification de `data/rassed/raw/`.

## Risques silencieux

1. Un lot sans ligne d'offre reste `offer_count_unknown` pour toujours (volontaire) : un
   test le fixe pour qu'une future « correction » à 0 ne fasse pas disparaître le signal.
2. Comptage partiel : le drapeau `offer_count_to_confirm` annote, il n'empêche pas ; un
   test vérifie le drapeau.
3. Repli silencieux sur le montant du marché : le test « offre basse alors que le montant
   signé est au-dessus de la limite » est la garde.
4. Appels multi-lots : baisse de couverture assumée (`estimate_not_per_lot`), d'où le
   libellé web.
5. N+1 `list_bids` : à surveiller sur un gros import, pas corrigé ici.
6. Couverture `LOW` : compte désormais des lots, pas des appels ; les tests de couverture
   sont mis à jour en conséquence.

## Definition of done

- Toutes les commandes `VALIDATE` vertes, `lint-imports` vert, `npm test` vert.
- Aucun `skip` ; aucune nouvelle migration ; aucun changement de `contract.py` public ;
  aucun import croisé entre modules.
