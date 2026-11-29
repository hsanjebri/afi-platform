# proc_preparation : préparation guidée d'un marché

Guide un agent de l'AFI, une question à la fois, pour préparer un nouveau marché (« L'AFI souhaite acquérir 50
ordinateurs. Aide-moi à préparer ce marché. »). Tout ce qui est factuel vient du code ; **aucun modèle n'est appelé**.

## Contrat

`contract.prepare(PreparationInput, *, as_of=None) -> PreparationAnswer` : lecture pure, sans effet de bord.

- Le client renvoie tout l'état (`PreparationInput`) à chaque tour, avec `answering` (l'élément qui vient d'être posé) et
  `answer` (le texte de la personne). Le serveur ne garde rien : l'estimation est confidentielle.
- Ordre des questions, une par tour : `nature`, `it_marker` (fournitures et études seulement), `amount`, `quantity_lots`,
  `delivery_date`, `planned_opening`, `budget_line`, `in_plan`. `nature`, `it_marker` et `amount` ne se sautent pas ; les
  autres acceptent « je ne sais pas » / « لا أعرف ».
- Une réponse remplace l'ancienne valeur (correction). Une réponse illisible, ou une date qui casse une règle (ouverture
  avant aujourd'hui, livraison au plus tard le jour de l'ouverture), repose la même question avec le `problem`, état inchangé.
- Une fois tout donné ou sauté : procédure et commission (`proc_legal_assistant.procedure_answer`), plan d'étapes daté
  (`steps.py`), documents à préparer (`proc_rules.preparation_documents`), vérification au plan annuel
  (`proc_contracts.find_plan_line`) et phrases de clôture. Chaque phrase porte une étiquette légal / contractuel / interne /
  recommandation.

`contract.create_checklist(PreparationInput, *, created_by, as_of=None) -> Draft` : le seul acte d'écriture, appelé
explicitement par une personne. Il crée un brouillon `preparation_checklist` « projet à valider » dans `proc_drafts`
(lisible par `SYNTHESIS_READER_ROLES` seulement, car il contient l'estimation) ; `ValueError("preparation_incomplete")` si
la préparation n'est pas complète. Une même préparation donne le même brouillon.

## Règles tenues

- Faits par le code, mots par des gabarits fr / ar / en (`texts.py`) : aucun appel à un modèle, donc aucune fuite possible de
  l'estimation vers un modèle (test AST et exécuteurs interdits).
- Aucune valeur de catalogue sans source : le catalogue actuel répond « à confirmer » pour les bornes, la commission, la
  publication, l'approbation et la notification. Seules les règles tenues par le catalogue sont datées.
- L'estimation n'est ni stockée, ni journalisée, ni auditée, ni mise dans `ConversationState` ; seul le brouillon la porte.
- BF18 : le module n'expose aucune fonction qui lance, publie, attribue, notifie ou envoie.
- `SCHEMA = "proc_preparation"` est réservé : le module ne crée aucune table.
