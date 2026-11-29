# Plan : issue #161, préparation guidée d'un marché (« aide-moi à préparer ce marché »)

Branche `issue-161-rassed-guided-tender-preparation-aide-mo`. Planifié le 2026-11-28.

## Objectif
Guider un agent de l'AFI dans la préparation d'un nouveau marché : une question à la fois, puis, par du code, la procédure,
la commission compétente, un plan d'étapes daté, la liste des documents à préparer et la vérification au plan annuel.
Un brouillon de checklist « projet à valider » est créé sur demande. L'assistant prépare, il ne lance, ne publie ni n'attribue
rien (BF18).

## Décisions (D1 à D9)
| # | Décision | Pourquoi |
|---|---|---|
| D1 | Nouveau module `proc_preparation`. `proc_legal_assistant` reste en lecture seule : lexique, lecture des montants et un indice d'intention seulement. | `test_boundaries.py` fige la lecture seule ; le brouillon est une écriture. |
| D2 | Aucun appel à un modèle dans la préparation. Questions, choix et phrases viennent de gabarits (fr/ar/en). | Les faits viennent du code. L'estimation ne peut pas fuir vers un modèle puisqu'aucun n'est appelé ; un test le prouve. |
| D3 | Tours sans état : le client renvoie tout `PreparationInput` à chaque tour. Rien dans `ConversationState`. | Un montant n'est jamais conservé côté serveur. |
| D4 | Création du brouillon par un appel séparé et explicite (`POST /preparation/checklist`). `prepare()` reste en lecture seule. | Porte de confiance (#50) et BF18. |
| D5 | Aucun seuil, borne, routage ni délai ajouté à `rules_draft.yaml`. Le catalogue actuel répond « à confirmer ». Un catalogue de test, construit uniquement dans les tests, prouve que le code choisit juste une fois les données confirmées. | Les faits ne s'inventent pas. |
| D6 | Le plan d'étapes part d'une date d'ouverture prévue donnée par la personne (« je ne sais pas » possible). Seules les règles du catalogue sont datées ; publication, approbation, notification : pas de date, avec la raison ; évaluation : « inactive jusqu'à la note AFI ». | Aucune règle du catalogue pour ces étapes. |
| D7 | Liste des documents : nouvelle section `preparation_documents` du catalogue, lue par `proc_rules`. Tous les articles sont `null`, statut `to_confirm`. | Aucune table document-article n'existe. |
| D8 | Vérification du plan : nouvelle fonction de lecture dans `proc_contracts` (`find_plan_line`), qui peut répondre `plan_not_loaded` ou `no_line_of_this_kind`. | `match_plan()` ne couvre que les marchés suivis. |
| D9 | Entrée par l'assistant juridique : `AssistantAnswer.suggest = "preparation"` (indice en lecture seule), puis un bouton « Préparer ce marché pas à pas ». | La phrase du jury marche là où il la tape. |

## Ordre des questions (une par tour)
1. `nature` ; 2. `it_marker` (fournitures et études seulement, si aucun repère informatique) ; 3. `amount` ;
4. `quantity_lots` ; 5. `delivery_date` ; 6. `planned_opening` ; 7. `budget_line` ; 8. `in_plan`.
`nature`, `it_marker` et `amount` ne se sautent pas. Les autres acceptent « je ne sais pas » / « لا أعرف ».

## Chemin nominal
« L'AFI souhaite acquérir 50 ordinateurs. Aide-moi à préparer ce marché. » → fournitures, informatique, quantité 50 ; la
question suivante demande le montant estimé TTC. Une fois les huit éléments donnés ou sautés : procédure et commission avec
article et version, plan d'étapes, documents, vérification du plan, phrases de clôture. Chaque phrase porte une étiquette
légal / contractuel / interne / recommandation.

## Cas limites
- Quantité lue comme montant (« 50 ordinateurs ») : la quantité n'est jamais un montant ; un nombre suivi de DT reste un montant.
- « service des achats » ne désigne ni les services ni les fournitures.
- Montant exactement à une borne : `to_confirm_by_person`, jamais deviné ; hors plage : `undetermined`.
- Date d'ouverture avant aujourd'hui refusée ; livraison avant ou le jour de l'ouverture refusée.
- Calendrier des jours fériés : 2026 estimé (Aïd), 2027-2028 inconnus : le plan signale `holidays_unknown_for_year` et ne date pas en silence.
- Plan annuel absent (`plan_not_loaded`) ou sans ligne de fournitures (`no_line_of_this_kind`) : dit tel quel.
- L'estimation ne sort jamais du brouillon (réservé à `SYNTHESIS_READER_ROLES`) : ni audit, ni journaux, ni `ConversationState`.
- Migration `proc_drafts_0005` : à chaîner sur `0004`, vérifier `alembic heads` avant fusion.

## À confirmer avec l'AFI (ne bloque pas la fusion)
1. Seuils de compétence des commissions, inclusion des bornes, procédure sous et au-dessus de la plage simplifiée (décret, art. 50).
2. Liste document-article pour la préparation.
3. Délais de publication, d'approbation et de notification ; activation de la cible d'évaluation de 15 jours.

Sans ces éléments, le catalogue actuel répond « à confirmer » ; les tests sur catalogue de test prouvent que le code choisit
la bonne réponse une fois les données confirmées.
