# proc_legal_assistant : assistant juridique Rassed

Répond à une question d'un agent AFI (français ou arabe) sur la procédure, la commission, un article ou un marché.
Lecture seule : l'assistant n'écrit dans aucun module et ne décide rien (BF18).

## Ce que fait `ask`

`contract.ask(AskRequest, *, can_read_risk, as_of=None, ports=None, runner=None, owner_id=None) -> AssistantAnswer`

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

## Mémoire de conversation

L'assistant n'écrit rien : le module `proc_conversation` garde des références seulement (marché, lot, article, nature,
catégorie, sections, langue), jamais un montant ni un texte de question. La route passe `owner_id` (l'utilisateur
connecté) ; sans `owner_id` (appel direct), il n'y a aucune mémoire et `conversation_id` reste vide.

- Un suivi (« Et pour ce même marché ? », « Non, le marché 15. », « Et pour 90 000 DT ? ») reprend les références
  gardées ; les faits sont recalculés par le code à chaque tour.
- Un montant n'est jamais un marché ni un lot : « Non, le marché 5000 DT. » ou « marché 5000 dinars » reçoit la réponse
  habituelle, sans mémoire. Un nombre seul dans un suivi donne `number_unclear`.
- Raisons de demande ajoutées : `target_missing` (aucun marché gardé), `number_unclear`, `amount_missing` (la procédure
  gardée a besoin d'un montant).
- Les identifiants viennent du serveur ; l'identifiant d'un autre utilisateur, inconnu ou expiré repart d'un état vide.
  `POST /assistant/conversations/reset` (`assistant: "legal"`) oublie la conversation de l'appelant (204).

## Langue de réponse et langue des sources

Les phrases de fait sont écrites par le code dans la langue de la réponse (français, arabe ou anglais). Le corpus
juridique n'a pas de texte anglais : pour une réponse en anglais, l'extrait est lu en français, puis en arabe, avec la
remarque « l'extrait est dans l'autre langue ». `Citation.language` est toujours la langue du texte source (`fr` ou
`ar`), jamais celle de la réponse, y compris quand l'article est absent ou que le corpus n'est pas chargé ; la
recherche interroge le corpus français pour l'anglais.

## Arabizi et mots de montant

Une question en arabizi (tunisien en lettres latines, chiffres pour certaines lettres) atteint la même route avec les
mêmes faits que ses versions en français, arabe, tunisien en écriture arabe et anglais. Le code la lit directement,
sans conversion ni modèle : `fasl` (article), `safka` / `safqa` / `sa9a` / `sfa9a` (marché), `9ist` / `qist` (lot),
`achghal`, `tazwid`, `i9tina`, `khadamet`, `dirasa` (nature) et `i3lamia` / `mouch i3lamia` (informatique ou non).
Les listes recopient `proc_conversation/cues.py` ; `test_parse_agrees_with_cues` signale toute dérive.

- Un chiffre collé à une lettre latine est une lettre, pas un nombre (`mta3`, `9adeh`, `3la`, `1er`). Seule une unité
  collée garde le nombre : `350k`, `350dt`, `dt350`.
- Les mots « mille », « million », `alf`, `k`, `thousand`, `ألف`, `مليون`… multiplient le nombre exactement
  (`Decimal`) : `350 alf dinar` vaut 350 000. Jamais ×1.
- `md`, `mdt`, `mil`, `milliard`, `مليار`, `bn` (milliers ou millions selon l'auteur) et un entier groupé avec un
  multiplicateur (`350 000 mille`) donnent `amount_ambiguous` : l'assistant demande, il ne devine pas.
- Langue de réponse : choix explicite, puis anglais détecté avec confiance, puis tunisien détecté avec confiance (toute
  écriture) répondu en arabe avec les modèles arabes du code ; sinon la langue de l'écran. Il n'y a pas de modèle de
  texte `aeb` : décision à confirmer par le product owner. Une question arabizi courte, à faible confiance, garde la
  langue de l'écran.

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
