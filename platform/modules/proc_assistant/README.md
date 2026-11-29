# proc_assistant

Module des agents produits de Rassed, bâtis sur le squelette `agent` (il importe `modules.agent.contract`
seulement). Il porte aujourd'hui l'agent de briefing de la Directrice Générale ou du Directeur Général ; l'assistant
juridique (#49) viendra dans son propre fichier (`legal.py`), avec sa rubrique et sa route, et réutilisera le
contrôle d'ancrage, les lexiques, les langues et le formateur de réponse par le code de ce module.

Le module ne possède aucune table (`SCHEMA = None`) ni réglage. Une migration racine
`proc_assistant_0001_schema.py` crée seulement le schéma `proc_assistant`. `health()` répond `ok` sans condition.

Règle : **les faits viennent du code, les mots viennent du modèle**. Chaque chiffre, date et risque d'une réponse
sort d'un outil (`proc_or`, `proc_contracts`) et est placé dans une ligne écrite par le code.

## Routes et outils

Une rubrique par type de question, exactement un outil par rubrique, tous en lecture seule.

| Rubrique | Outil | Donnée utilisateur | Source |
| --- | --- | --- | --- |
| `at_risk` | `lots_at_risk` | aucune | risques des lots ouverts (`proc_or`) |
| `tender` | `tender_status` | numéro de marché | risque d'un marché |
| `save_tender` | `save_tender_options` | numéro de marché | pistes pour sauver un marché |
| `save_all` | `save_all_options` | aucune | pistes pour tous les marchés |
| `schedule` | `commission_schedule` | aucune | planning des commissions |
| `what_if` | `what_if_evaluation` | délai d'évaluation | simulation |
| `alerts` | `current_alerts` | aucune | alertes (`proc_contracts`) |
| `portfolio` | `open_portfolio` | aucune | marchés ouverts |
| `reminder_help` | aucun (réponse fixe) | | texte du code |
| `out_of_scope` | aucun (réponse fixe) | | texte du code |

## Marché « à risque »

Un lot ouvert dont le risque est au moins `AT_RISK_THRESHOLD = 0,5` (seuil **interne**, le même que `save_all`)
ou dont les drapeaux contiennent `expired`. Un lot dont le risque ne peut pas être calculé est **toujours listé**
avec « risque non calculable : données manquantes », sans nombre, en tête de liste, et n'est jamais coupé. Les
lignes calculées sont plafonnées à `MAX_LINES = 10` ; une ligne du code donne le nombre de lignes non listées.
Les risques simulés gardent l'étiquette « simulé » dans leur ligne et dans le résumé.

## Garanties

- G1. Une réponse du modèle n'est livrée que si chaque chiffre se trouve dans un fait d'outil.
- G2. Un nombre écrit en lettres, un ordinal, une fraction, un multiplicateur ou un duel (français, anglais, arabe, tunisien, arabizi) rejette la réponse.
- G3. `un` / `une` / `a` / `one` en contexte de comptage rejette la réponse ; ailleurs elle passe.
- G4. Un quantificateur vague (`plusieurs`, `aucun`, `برشا`...) rejette la réponse : les comptes sont donnés par le code.
- G5. Une unité après une valeur, un mot de signe avant une valeur ou un seul mot entre deux valeurs rejette la réponse, quel que soit le séparateur.
- G6. Une réponse rejetée est remplacée en entier par la réponse du code, sans mot du brouillon.
- G7. Un brouillon de relance n'est créé que sur `reminder_alert_id`, par `proc_drafts`, en attente (« projet à valider ») ; le module ne valide, n'envoie ni ne notifie jamais.
- G8. Une question, quoi qu'elle dise, ne crée jamais de brouillon.
- G9. Une relance exige au moins un rôle de `EDITOR_ROLES` ; les rôles de lecture reçoivent le briefing et un refus.
- G10. Une donnée confidentielle n'atteint jamais un modèle non local ; sans modèle local, la réponse du code.
- G11. Aucune sortie d'outil ne porte de nom de soumissionnaire, de montant ni d'estimation.
- G12. Chaque risque garde son étiquette « simulé » ou « constaté » ; une réponse qui le dit mesuré est rejetée.
- G13. « Quels marchés sont à risque ? » liste chaque lot ouvert au seuil ou expiré, avec risque et étape bloquante, et chaque lot non calculable.
- G14. `brief` termine toute question par un résultat documenté et un texte du code, et ne lève que les trois erreurs de relance.
- G15. Les lignes de pistes en arabe et en tunisien portent la date ou le nombre de jours de chaque action.
- G16. La langue de la réponse suit la question (français, arabe, tunisien en écriture arabe, arabizi).

## Mémoire de conversation

Une question peut porter un `conversation_id` (22 caractères, généré par le serveur ; un identifiant inconnu,
expiré, ou d'un autre utilisateur donne une conversation neuve avec un nouvel identifiant). L'état retenu
(`proc_conversation`) ne contient que des références : marché, route, durée en jours, langue demandée. Jamais de
texte, de montant, de nom ni d'estimation. `memory.converse` encadre `_ask` et n'appelle aucun modèle.

- Un suivi (« ce même marché », « non, je voulais dire… », « et… ») hérite de la référence mémorisée, et une
  correction reprend la route. Un seul nombre hérité par tour, choisi par la route : durée pour `what_if`, marché
  sinon. Il est ajouté à la question en chiffres seuls, ` (12)` : les modèles ne voient qu'un jeton. Si la question
  contient déjà cette valeur, rien n'est ajouté et ce nombre ne compte que s'il porte son propre indice.
- Un suivi sans marché mémorisé, un nombre nu (« Non, le 15 ») ou un montant (« Non, 5000 DT ») sont demandés sans
  appeler l'agent (`needs_input`, état inchangé). Un numéro d'article n'est jamais ambigu.
- Garde de liaison : sur un suivi, l'appel d'outil exécuté ne doit avoir lié qu'un nombre indiqué dans la question
  ou le chiffre ajouté (repéré par son affichage exact, jamais par l'ordre des faits) ; sinon la réponse est
  remplacée par `needs_input` et l'état reste inchangé.
- Références prouvées : le marché retenu est celui que l'outil a réellement utilisé, indiqué ou hérité ; un nombre
  non indiqué l'efface ; un montant laisse tout l'état inchangé. Même règle pour la durée sur `what_if`.
- Un échec de la mémoire ne fait jamais échouer une question. La relance (reminder) ne porte aucune conversation.

## Résultats de `brief`

`answered` (texte du modèle, contrôlé), `code_answer` (réponse bâtie par le code), `needs_input`, `out_of_scope`,
`refused`, `unavailable`, `tool_failed` (textes du code), `draft_prepared` (relance en attente). `brief` ne lève que
`ReminderNotAllowed`, `ReminderAlertNotFound` et `ReminderRejected`.

## Niveau de données

La question et chaque outil sont au niveau `confidential` : seul un modèle local (Ollama) les reçoit. Les trois
tâches sont déclarées sur `ollama.chat` sans repli. Aucun outil ne copie `awardee`, `amount_tnd`, `object`,
`weight_kdt`, `expired_weight_kdt` ni estimation. Sans modèle local, la réponse est celle du code.

## Langues

Français, arabe et tunisien (réponse en écriture arabe). Une question en arabizi est convertie en écriture arabe
avant le graphe. L'arabe de droite à gauche est l'affaire de l'écran (aucun écran ici).

## Briefing audio du matin (60 s)

`morning_briefing.py` bâtit chaque matin un texte français d'environ 60 secondes (900 caractères au plus,
15 caractères par seconde) à partir des alertes changées le jour (`proc_contracts.alerts_changed_on`), des lots
devenus critiques depuis la veille (recalcul de la veille sur `snapshot_as_of` avec la même graine) et du lot le
plus exposé avec ses pistes de sauvetage (`proc_or.save_tender`).

- **Aucun modèle.** Le texte vient d'un gabarit du code ; chaque affichage chiffré est enregistré comme fait
  d'outil et `grounding_problems` vérifie le résultat dans les tests. Ni montant, ni soumissionnaire, ni offre,
  ni estimation.
- **D1 (à approuver par le propriétaire du dépôt) :** le texte part au TTS à `level="internal"`, le seul niveau
  auquel les modèles TTS sont déclarés. À `confidential`, l'appel est toujours refusé.
- **D6 :** livraison Telegram au rôle `director_general` ; le WAV part en `sendDocument` avec le texte en légende.
  Si la parole est refusée ou indisponible, le texte seul part en `sendMessage`. Rien n'est conservé : ni texte
  ni audio en base, dans Redis ou dans les journaux.
- La tâche Celery `proc_assistant.morning_briefing` est enfilée à la fin de `proc_contracts.daily_alerts` avec la
  date de la synchronisation ; elle ne peut pas tourner avant les alertes du jour. Un échec du briefing ne change
  jamais le résultat de la synchronisation.
- Le texte finit toujours par la phrase BF18 : information interne, aucune décision. Les pistes sont
  « recommandation » et « simulé ».

## Risques résiduels

- Les lexiques stricts rejetteront beaucoup de réponses naturelles d'un vrai modèle : la réponse du code les remplace, et on ne mesure pas ici la fréquence.
- La qualité du tunisien produit par un modèle local n'est pas vérifiée par un test.
- La liste des lots à risque vient d'un seul appel `proc_or` (`lot_risks_and_steps`) par tranche de `MAX_LOTS_PER_CALL` lots ouverts : risques et étapes bloquantes calculés dans un même contexte, identiques à ceux de `tender_risk`.
- Les risques sont « simulé » : ils ne sont pas des mesures.
