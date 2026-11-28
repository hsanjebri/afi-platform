# Rassed : scores de risque du briefing DG pour les rôles hors RISK_READERS

- **Issue :** #162
- **Kind / product :** features · rassed
- **Modules touchés :** `platform/modules/proc_assistant`, tests de `platform/app/tests/`, `web/` (puces du briefing)
- **Date :** 2026-11-28

## Décision (à consigner sur #162)

**Masquer.** Le briefing reste ouvert à `READ_TENDERS` (alertes, portefeuille, exécution), mais le risque par lot
et les sorties des modèles de décision (pistes de sauvetage, what-if, calendrier des commissions) ne sont servis
qu'aux `RISK_READERS` (= `PLANNING` : procurement_officer, committee_secretariat, director_general).

Même barrière que le tableau de bord (`insights`), l'assistant juridique (`can_read_risk`), les routes risque et
recherche opérationnelle (`access.py`) et la décision `dg_synthesis` de #160. Autoriser l'audience du briefing à
voir le risque contredirait ces quatre points.

La barrière est posée **avant l'exécution de l'outil** (dans la spec de l'agent et dans le repli sans modèle),
jamais comme un filtre sur le texte de la réponse : aucun fait de risque n'atteint un rôle non autorisé, ni le
modèle, ni la trace.

## Choix de conception

| Décision | Choix |
|---|---|
| Sujets protégés | `RISK_TOPICS` = at_risk, tender, save_tender, save_all, what_if, schedule |
| Sujets ouverts | alerts, portfolio, execution_status |
| Question libre, rôle hors lecteurs | la spec retire les six routes et outils de risque et ajoute une route à réponse fixe `risk_reserved` |
| Sujet direct protégé, rôle hors lecteurs | spec à route unique `risk_reserved` : choisie sans modèle, réponse fixe, issue `out_of_scope` |
| Sans modèle, rôle hors lecteurs | « indisponible », aucun appel d'outil |
| `RISK_READERS` | copie dans `proc_assistant/contract.py` (pas d'import entre modules), épinglée par test à `POLICY` |
| Rôle | `can_read_risk(roles)` : au moins un rôle lecteur ; ensemble vide : refusé |
| `build_spec` | paramètre `can_read_risk`, **faux par défaut** (échec fermé) |

Alternatives écartées : filtrer le texte de la réponse (fuite par la trace, la reconstruction par le code, les
variantes arabes) ; passer la route en `PLANNING` (retire alertes et portefeuille aux rôles de lecture) ; importer
`insights.RISK_READERS` (couplage entre modules).

## Unités

1. **U1 `proc_assistant`** : `RISK_READERS`, `RISK_TOPICS`, `can_read_risk`, route `risk_reserved`, `build_spec`,
   repli sans modèle. Tests : `tests/test_risk_access.py`.
2. **U2 `app`** : épingle `RISK_READERS` = `POLICY` = `insights` = assistant juridique ; cas HTTP et de bout en bout.
3. **U3 `web`** : les puces « à risque » et « sauver » ne sont proposées qu'aux lecteurs ; message `riskReserved`.

## Tests (bornes comprises)

- `can_read_risk` : les six rôles de lecture, ensemble vide, rôle lecteur mêlé à un non-lecteur, rôle hors lecture.
- Partition des sujets : `RISK_TOPICS` ⊂ sujets du briefing, sujets ouverts exacts.
- `build_spec` par défaut : aucun outil de risque ; lecteur : les neuf outils ; sujet protégé : route unique, aucun outil.
- Rôle hors lecteurs, sujet protégé : aucun appel de modèle ni d'outil, issue `out_of_scope`, route `risk_reserved`.
- Sans modèle : lecteur garde la liste des lots à risque (62 %), non-lecteur n'en reçoit aucune.
- Texte réservé sans chiffre, dans chaque langue.

## Interdits

Aucun risque, seuil ni décision de rôle produit ou filtré par un LLM ; aucun élargissement de `/assistant/briefing`
(reste `READ_TENDERS`) ; aucun changement de `proc_or`, `insights`, `proc_legal_assistant` ; aucun envoi, attribution
ni notification ajouté (BF18).

## Plan de QA (staging)

1. Compte `finance` sur `/fr/rassed/briefing` : deux puces (alertes, portefeuille) et la note `riskReserved` ;
   « quels marchés sont à risque ? » : texte réservé, aucun pourcentage.
2. Idem en arabe (RTL) et en dialecte tunisien.
3. `finance` : `POST /assistant/briefing {"topic":"save_all"}` : `out_of_scope`, route `risk_reserved`, trace sans étape d'outil.
4. `director_general` : quatre puces, réponse à risque (pourcentage simulé), what-if et sauvetage répondent.
5. Modèle local arrêté : `finance` reçoit « indisponible », `director_general` la liste de code des lots à risque.
6. Compte `finance` + `director_general` : briefing complet.
