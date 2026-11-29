# Plan #297 — Dalila : assistant texte libre et voix

Branche : `issue-297-dalila-free-text-and-voice-assistant-tha`.

## Pourquoi

Le visiteur de Dalila ne peut aujourd'hui que suivre le chemin guidé (#30) : le texte tapé n'est lu qu'à
l'étape de la surface, tout autre message reçoit « reformulez ». Le widget (#33, #217) répond par le même
agent guidé. Il faut répondre à des questions libres en cherchant dans les données de l'AFI et en les montrant,
comme les assistants de Rassed (`proc_assistant`, `proc_legal_assistant`).

## Périmètre de ce changement

Un assistant Dalila : conversation en texte libre à toute étape, sur la page `/dalila` et dans le widget, dans
les langues de la plateforme (fr, ar/derja, en, de, tr) avec l'Arabizi.

- **Routes et outils** (un outil en lecture seule par route, comme `proc_assistant`) :
  - trouver un terrain : le classement guidé de #30 (`dalila_tools.rank_lots`), entré par le texte libre ;
  - faits d'une zone et d'un lot, services et proximité (`dalila_tools`) ;
  - activités autorisées et interdites par zone (`dalila_activities`, #27) ;
  - zones dotées d'un équipement donné (`dalila_semantic.zones_for`) ;
  - questions sur les textes et procédures de l'AFI : recherche par sens (`dalila_semantic.search_knowledge`),
    réponse avec citations ;
  - incitations et qualification : tant que le catalogue de #132 est vide, « aucune source écrite » (jamais une
    règle énoncée) ;
  - étude de projet PDF (#42) quand un lot est choisi.
- **Faits du code, mots du modèle** : chaque chiffre, lot, zone, verdict d'activité et citation vient d'un outil
  et passe la porte de fondement partagée (`modules.grounding`) avant envoi ; un échec retombe sur la réponse
  écrite par le code.
- **Mémoire de conversation** entre les tours (« et le suivant ? », « compare avec le lot 12 »), en réutilisant
  l'état guidé de #30 pour que la carte (#32) montre les lots dont parle l'assistant.
- **Sécurité** : données personnelles retirées avant tout appel modèle (`guards`) ; documents récupérés traités
  comme des données (`guards.wrap_untrusted`), jamais comme des instructions ; hors-sujet refusé poliment
  (approche de `proc_assistant.briefing.OUT_OF_SCOPE`) ; rien n'est décidé ni envoyé au nom du visiteur (BF18).
- **Voix entrante et sortante** : la question est transcrite par `voice.transcribe` (route plateforme), passe par
  `converse`, et la réponse est lue par `voice.speak` dans la voix de Dalila (produit `dalila`, niveau `public`).
  Le texte parlé est exactement le texte écrit vérifié, jamais une seconde sortie modèle. Un consentement refusé
  ou une transcription échouée retombe sur le texte ; l'allemand et le turc n'ont pas d'audio.
- Les boutons guidés restent des raccourcis ; l'assistant peut les proposer.

## Décisions

- **D1 — Widget** : hors périmètre de ce PR. Le widget n'appelle pas `dalila_conversation` et garde son
  `DeterministicAnswerer` ; une issue de suivi portera l'appel au module. Décision enregistrée, pas silencieuse.
- **D2 — Langues** : fr, ar (+ derja par `language.detect` = `aeb`), en, de, tr, plus l'Arabizi converti par code.
  de et tr restent sans voix.
- **D3 — Lignes d'évaluation** : séparées sous `ops/`, hors de ce PR.

## Ordre des unités

Chaque unité est un commit, sujet `dalila_conversation: ... (#297)`.

0. Ce plan.
1. **Contrat** (`contract.py`) : `Outcome` gagne `answered`, `no_source`, `out_of_scope`, `refused` ;
   `ANSWERED_OUTCOMES` ; `AnswerCitation` (copiée par code, jamais par le modèle) ; `ConverseReply` gagne
   `citations` et `route` ; `DialogueState` gagne `last_route` et `focus_lot_id`, sans texte libre.
2. **Routeur texte libre** (`route_free_text.py`) : règles déterministes d'abord (gouvernorat, surface, lot,
   zone, activité, équipement, texte AFI, incitation, étude, mémoire), tâche modèle `dalila.free_route` pour
   l'ambigu, sortie validée contre l'énumération ; hors-sujet refusé poliment.
3. **Réponses code** (`answers.py`) : une fonction par route, textes écrits par le code, `facts` pour la porte,
   `citations` copiées des outils ; catalogue vide → `no_source`, jamais une règle.
4. **Porte de fondement** (`gate.answer_gate_problems`) : `grounding_problems` sur le texte final moins
   `missing_tool_fact`, chiffres et citations inventés rejetés ; échec → texte code exact.
5. **Rédaction modèle** (`draft_answer.py`, `spec.py`, `inference/registry.yaml`) : `dalila.free_route` (decide)
   et `dalila.answer_draft` (generate) ; `redact_personal_data` sur l'entrée, `wrap_untrusted` sur les extraits ;
   aucun passage confidentiel vers un modèle externe.
6. **Mémoire** (`flow.py`) : « suivant » et « compare » résolus sur `shown_lot_ids` / `chosen_lot_ids` seulement,
   bornes `MAX_CHOSEN_LOTS` ; `forget` et le TTL effacent les nouveaux champs (l'état entier est stocké).
7. **Vocal** (`spoken.py`) : le tour parlé réutilise `converse` et `voice.speak` ; texte parlé = texte écrit ;
   consentement refusé ou transcription vide → repli texte.
8. **HTTP** (`adapters/http.py`, `app/tests/test_api_dalila_conversation.py`) : la route ne fait que traduire
   HTTP ↔ contrat, les nouveaux champs passent tels quels.
9. **Web** (`components/dalila/conversation.tsx`, `lib/dalila-conversation.ts`, messages fr + ar) : champ texte
   libre à toute étape, boutons gardés, citations avec étiquette de type, « simulé », micro push-to-talk (#61),
   texte écrit affiché à côté de l'audio.
10. **QA** (`test_done_when.py` étendu) : les trois questions du Done-when en fr, ar et Arabizi, vrai gate.

## Interdits

- Aucun chiffre, lot, zone, verdict d'activité, citation ou seuil écrit par le LLM.
- Pas d'assouplissement de `CARDS_ALLOWED_PROSE` / `LOT_VALUE_IN_PROSE` ; pas de règle d'incitation tant que le
  catalogue est vide.
- Aucune décision ni envoi au nom du visiteur ; la carte et le PDF sont des lectures.
- Aucune donnée personnelle ni passage confidentiel vers un modèle externe ; pas de texte libre dans
  `DialogueState` ni dans les logs.
- Documents = données ; aucune clé dans le repo ; `data/rassed/raw/` intact ; pas d'import inter-modules hors
  `contract.py`.

## Vérification

À chaque unité : `cd platform && python -m pytest <tests touchés> -x -q && lint-imports` (quand les imports
changent). Vérification finale :

```
cd platform && AFI_TESTS_FORBID_SKIPS=1 python -m pytest modules/dalila_conversation modules/inference \
  app/tests/test_api_dalila_conversation.py -x -q && lint-imports
cd web && npx vitest run tests/dalila-conversation-screen.test.tsx tests/dalila-conversation.test.ts
```
