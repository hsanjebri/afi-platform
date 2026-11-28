# proc_legal_assistant : assistant juridique Rassed

Répond à une question d'un agent AFI (français ou arabe) sur la procédure, la commission, un article ou un marché.
Lecture seule : l'assistant n'écrit dans aucun module et ne décide rien (BF18).

## Ce que fait `ask`

`contract.ask(AskRequest, *, can_read_risk, as_of=None, ports=None, runner=None) -> AssistantAnswer`

1. `parsing.py` lit la question : références de marché et de lot, articles, montant (`Decimal` exact, jamais de float).
2. `targets.py` résout le marché par `proc_contracts` ; `nature.py` fixe la nature et la catégorie.
3. Le code choisit les sections : `tender`, `article`, `procedure`, sinon `search`.
4. `facts.py` écrit chaque phrase à partir de modèles fixes fr/ar remplis par les résultats des contrats ; l'étiquette
   (légal, contractuel, interne, recommandation) est connue par construction.
5. `notes.py` propose au plus deux notes d'un catalogue fermé.
6. Nature, catégorie, montant ambigu ou cible inconnue : la réponse est une question (`needs_input`), sans fait et sans
   appel au modèle. La question fait au plus 2000 caractères.

## Garantie : aucun texte écrit par un modèle

- Les phrases viennent de modèles de texte ; les notes viennent du catalogue `NOTES` (texte fr et ar écrit dans le code).
- Le modèle ne fait que choisir des identifiants de notes parmi des options énumérées (squelette d'agent, routes à
  réponse fixe). Le texte de sa réponse n'est jamais lu : seuls `outcome` et `route` le sont (tests AST).
- Ajouter ou reformuler une note est un changement de code, relu en revue, avec son test.
- Sans modèle local, la réponse contient les faits seuls et la remarque « notes explicatives indisponibles ».

## Local uniquement

Tout appel au modèle se fait au niveau `confidential` ; la recherche juridique encode aussi la question à ce niveau.
Le modèle ne voit jamais un fait : ni montant, ni attributaire, ni estimation. Le risque d'un marché (« simulé »)
n'est inclus que si l'appelant passe `can_read_risk` (`RISK_READERS`, égal aux rôles de la route de risque).

## « À confirmer »

Une règle légale non confirmée par une personne porte l'indicateur `to_confirm` et sa clause de statut ; la version
citée est alors celle du corpus, non confirmée. La commission n'est citée que si une règle de routage précise est
active. Une date de validité légale n'est montrée que si elle est citable. Un corpus fictif est signalé.

## Resterait à faire par une personne

- Importer le vrai décret, lier le texte de citation et confirmer les règles (`rassed confirm-rule`).
- Exécuter l'assistant avec un vrai modèle local et vérifier les faits, la version confirmée et les notes choisies.
- Le montant est une estimation toutes taxes comprises : une personne vérifie la nature et la borne.
