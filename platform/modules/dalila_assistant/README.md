# dalila_assistant — assistant en texte libre de Dalila (issue #297)

Le visiteur écrit une question libre, à tout moment, en fr, ar, en, de, tr (derja et Arabizi compris en entrée).
Le code protège, cadre et route la question ; **un seul outil en lecture seule** répond ; chaque chiffre, tableau
et citation est écrit par le code. Le modèle ne met des mots que sur cinq routes, et son texte est contrôlé avant
l'envoi ; sinon le texte du code part. La mémoire ne garde que des codes.

| Élément | Rôle |
|---|---|
| `contract.py` | surface publique : `ask`, `ask_spoken`, `forget`, `widget_port`, `health` et les modèles de `models.py` |
| `models.py` | `AssistantRequest`, `AssistantReply`, `Block`, `Citation`, `Focus`, `StudyLink`, `SpokenAskRequest`, `SpokenAssistantReply` |
| `routes/base.py` | types internes : `AssistantState`, `RouteCall`, `RouteContext`, `RouteResult`, `RouteDefinition` |
| `routes/__init__.py` | `ROUTE_MODULES` et `definition(route)` (import paresseux) |

Pas de table (`SCHEMA = None`) : l'état est dans Redis, sous `afi:dalila_assistant:v1:`.
Aucun import d'un autre module hors de son `contract.py` (`lint-imports`).
Tâches d'inférence : `dalila.assistant_route` (choix de route si le code hésite) et `dalila.assistant_draft`.
