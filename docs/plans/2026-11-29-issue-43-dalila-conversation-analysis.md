# Plan — issue #43 : Dalila, analyse de conversation (profil, intention, étape, sentiment)

- **Issue :** #43 (`Part of #43` : l'écran du parcours investisseur #40 lit `insights.investor_journey_signals` ; ne pas fermer #43 sur cette PR)
- **Branche :** `issue-43-dalila-conversation-analysis`
- **Modules touchés :** `inference` (registre), `dalila_conversation`, `insights`, `app/tests`
- **Plan item :** D2-07 · phase 2 · vague 3
- **Date :** 2026-11-29

## Périmètre

Chaque tour tapé d'un visiteur (au moins 3 lettres ; ni bouton ni nombre seul) est analysé en arrière-plan par quatre
tâches locales `decide` : `dalila.analysis_profile`, `_intent`, `_stage`, `_sentiment`. Chacune choisit dans une liste
fermée écrite en code. Le résultat est stocké comme un événement codé `dalila_conversation.turn_analysed`, clé : la
référence de session du visiteur (`identity.visitor_session_ref`, PR #233, déjà livrée).

`insights.investor_journey_signals(day_from, day_to)` sert des lignes par jour, avec le plancher de 5 sessions jugé
par jour. C'est l'interface que consomme l'écran #40.

## Règles

- Faits par le code, choix par un modèle de décision, mots par le LLM : le seuil de confiance 0,5 est une constante de
  code (`recommendation`), `confidence_threshold()` est l'endroit où #24 branchera ses seuils.
- Texte rédigé par code ; seul le texte rédigé va à un modèle **local** (`local_only: true`). Avant chaque appel, la
  charge utile redite doit rester identique, sinon aucun appel.
- Un choix de probabilité ≥ 0,5 est gardé, sinon `unknown`. Une panne ne produit aucun événement.
- Ni texte, ni texte rédigé, ni identifiant de conversation sur le bus, Redis, Celery, journaux ou événement.
- L'analyse n'envoie ni ne décide rien (BF18) ; la réponse du tour n'est jamais modifiée.
- « étape » = étape du parcours investisseur, liste fermée propre (pas `Step` du dialogue).

## Unités (une ou plusieurs commits chacune, tests verts avant la suivante)

| Unité | Contenu |
| --- | --- |
| U0 | ce plan et les décisions 43-0 à 43-4 de `docs/AUDIT_LOG.md` |
| U1 | `inference/registry.yaml` : quatre tâches `decide`, `background`, `local_only`, `max_attempts: 1` |
| U2 | `dalila_conversation` : contrat (`Literal` fermés, `TurnAnalysis`, `should_analyse`, `analyse_turn`, `MIN_CONFIDENCE`) et coeur `turn_analysis.py` |
| U3 | `insights.projection` : allowlist et dimensions de `turn_analysed` ; `CAPTURED_EVENTS` |
| U4 | `insights.investor_journey_signals` (`dashboard_journey.py`) |
| U5 | `analysis_runner.py` (file bornée, un travailleur), `publish_analysis`, branchement dans `converse()` |
| U6 | test de bout en bout `platform/app/tests/test_api_dalila_analysis.py` |

## Écarts connus

- Le limiteur #23 réserve déjà la place `live` : la porte « différer l'analyse pendant une réponse » n'est ajoutée que
  si le test d'isolation échoue sans elle. Le risque entre processus reste l'issue #245.
- La voix (`spoken.py`) passe par `converse()` : elle est couverte sans code en plus.

## Ce qui peut casser en silence

- `TURN_ANALYSED` oublié dans `INSIGHT_EVENTS` : allowlist verte, rien capturé (test sur `CAPTURED_EVENTS`).
- `unknown` utilisé pour une panne : échecs invisibles.
- Plancher jugé sur le total ou sommé entre jours : fuite de petites cellules.
- Tests de bornes vides si le faux adaptateur renvoie une distribution fixe.
- `options_level=None` = confidentiel : toujours explicite.
