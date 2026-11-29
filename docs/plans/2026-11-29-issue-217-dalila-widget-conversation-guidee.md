# Plan #217 — Le widget Dalila et la conversation guidée

**Statut :** approuvé. **Complexité :** élevée. **Base examinée :** `63c7567`, branche
`issue-217-dalila-widget-answer-through-the-guided`. **Périmètre :** le widget autonome servi par l’agent de
conversation guidée de #30, sans changer les règles de confidentialité ni la page Dalila existante au-delà de la
génération arabe décidée ici.

## Résultat attendu et décisions

Un visiteur ouvre le nouveau widget en français ou en arabe, choisit un gouvernorat, une zone et une surface, voit
jusqu’à trois cartes classées et leurs sources, puis peut sélectionner les lots proposés. Les cartes et les sources
proviennent d’un seul résultat `rank_lots` ; le modèle ne produit qu’une introduction sans fait.

1. **Par défaut, nouveau script en fr/ar : parcours guidé.** Un bouton distinct « question sur cette page » utilise
   le répondeur déterministe existant et les `zone_code`/`lot_id` fournis par l’hôte. Le parcours guidé signale
   qu’il ne présélectionne pas la page.
2. **Compatibilité :** une ancienne requête sans `mode` reste déterministe ; `en` reste déterministe, en anglais.
   `/carte/chatbot` garde sa forme et le répondeur provisoire ; `session_id` n’est qu’un écho.
3. **Pannes :** pas de bascule automatique en milieu de conversation. Modèle indisponible ou prose rejetée : les
   cartes et l’introduction de code restent. Outil indisponible : réponse guidée indisponible, avec redémarrage.
   État perdu ou expiré : nouveau départ annoncé (`restarted=True`).
4. **Confidentialité et prose :** le seul outil visible du modèle rend un indicateur constant. Le classement complet
   reste privé au processus ; la prose générée n’est jamais renvoyée à un autre appel de modèle. Seules des
   introductions génériques d’une liste fermée, en français et en arabe, sont acceptées. Cela remplace la
   réécriture arabe et la seconde lecture du classement de #30 D6/D14 ; la porte de fondement reste appliquée au
   texte final affiché.
5. **Durée de session :** identité aléatoire en mémoire du script, stable tant que la page reste chargée. Pas de
   persistance entre rechargements. L’expiration serveur reste 1 800 s d’inactivité par défaut, configurable.

## État vérifié et frontières

- `dalila_widget/service.py` choisit `DeterministicAnswerer` ; `use_conversation_port(None)` le restaure.
- `dalila_conversation/contract.py` impose `(device_id, conversation_id, text XOR choice)` ; `memory.py` clé l’état
  avec les deux identifiants.
- `agent/graph.py` transmet une vue de l’outil ; `dalila_conversation/service.py` peut ensuite réécrire.
- `dalila_tools/models.py` fournit le classement, `candidates_source`, les sources par lot et par partie du score.
- `web/public/widget.js` ne rend aujourd’hui ni cartes ni clés de choix.

Chaque import entre modules passe par `contract.py`.

## Contrat de bout en bout

```text
WidgetRequest:
  mode: "direct" | "guided" = "direct"       # absence = ancien client
  action: "start" | "turn" | "resume" = "turn"
  question: Question | None = None
  choice: str | None = None                    # CHOICE_KEY_PATTERN
  device_id: str | None = None                 # DEVICE_ID_PATTERN
  conversation_id: str | None = None           # CONVERSATION_ID_PATTERN
  context: PageContext = PageContext()

direct: action=turn, question seule, 1..1000 caractères après strip ; aucun identifiant ni choix.
guided/start: fr ou ar, device_id, sans question/choice/conversation_id.
guided/turn: fr ou ar, device_id + conversation_id, question XOR choice ; question 1..500 caractères.
guided/resume: fr ou ar, device_id + conversation_id, sans question ni choice.
Tout autre assemblage, langue, clé ou identifiant mal formé : 422 redacted/invalid_request.
```

`ask(request: ConversationRequest, *, access: SiteAccess | None = None) -> ConversationAnswer`. Pour `guided`,
`ask` exige l’accès fiable, rédige la question si elle existe, puis remplace l’identité du navigateur par
`sha256("dalila-widget-v1\0" + access.key_id + "\0" + device_id).hexdigest()` avant le port. Le hash est un espace
de noms, pas une authentification. Les appels directs internes restent possibles sans `access` ; un appel guidé sans
accès échoue fermé.

Le contrat de réponse du widget est étendu : `FollowUp(label, question|choice)`, `WidgetRankedLot(rank, lot_id,
zone_code, zone_name_fr, zone_name_ar, area, score, max_score, sources)`, et `ConversationAnswer` porte
`conversation_id`, `step`, `outcome`, `ranked`, `candidates`, `simulated`, `restarted`, `ranking_config`,
`ranking_version`.

## U1 — Frontière `dalila_conversation`

Contrat public ajouté : `ScoreProvenance`, `LotProvenance`, `RankingProvenance`, `ConverseRequest.reset_on_missing`,
`ResumeRequest.conversation_id` facultatif, `ConverseReply.provenance` et `restarted`,
`build_spec(language, *, ranking, context)`.

- `spec.build_spec` construit un `ToolSpec` dont la fonction ferme sur l’instantané complet et refuse toute
  divergence de paramètres. Son `output_model` est `RankingModelView`, dont le seul champ public est
  `ready: Literal[True]` ; l’instantané est dans un `PrivateAttr`.
- Supprimer la constante `DALILA_SPEC` construite à l’import ; adapter ses consommateurs.
- `max_redrafts=0` ; plus d’appel à `rewrite_reply`.
- `texts.py` porte au moins deux introductions fixes non factuelles par langue ; la sortie du modèle n’est acceptée
  que si elle égale l’une d’elles après `strip`. Sinon l’introduction de code est utilisée.
- Envelopper `agent.run` : une exception inattendue après le classement rend l’introduction de code avec les cartes
  et sources de l’instantané.
- La provenance copie `candidates_source`, `lot.sources`, chaque `ScorePart.sources` et `absence_source`,
  `data_version` et `config` ; aucune source inventée.
- `reset_on_missing=True` : comparer l’ID rendu par `memory.begin` à l’ID demandé avant `_turn` ; différent ⇒ état
  initial, sauvegarde si possible, `restarted=True`, sans appliquer le texte ou le choix périmé.

## U2 — Frontière `dalila_widget`

- `WidgetRequest` exactement comme ci-dessus ; `ask` prend `access` facultatif ; `ConversationPort.answer` inchangé.
- Un composite est le port par défaut : guidé pour `mode=guided`, déterministe pour `mode=direct` et
  `channel=legacy`. `use_conversation_port(None)` restaure le composite.
- L’adaptateur guidé appelle exclusivement `dalila_conversation.contract.resume/converse`, avec
  `reset_on_missing=True` sur les tours, langue `fr`/`ar`, identité déjà cadrée.
- Les scores Decimal restent exacts jusqu’à la sérialisation JSON ; `RowRef.value` devient `RowSource.row` ;
  `CountSource` devient lignes ou agrégat sans mélange ; `data_version.finished_at.isoformat()`.
- L’HTTP autorise avant lecture du corps, garde codes/CORS/quota, transmet `SiteAccess` à `contract.ask`.
- `mode=direct` sérialise exactement les six champs historiques ; chaque suivi ne porte que `label` et `question`.
  Le mode guidé sérialise la forme étendue. `answer_legacy` reste le répondeur direct.

## U3 — Frontière `app`

Prouver que `app.api.app`, sans injection de port dans le test, traite le contrat HTTP de U2 : démarrage guidé,
isolation appareils/clés, expiration, compatibilité legacy/direct, refus avant réponse. Aucune nouvelle route.

## U4 — Frontière `web`

- `web/public/widget.js` reste un Web Component autonome ; libellés fr/ar embarqués et cohérents avec
  `web/messages/fr.json` et `web/messages/ar.json`.
- `device_id` par `crypto.getRandomValues` (au moins 128 bits), une fois par instance ; si indisponible, le guidage
  est désactivé et la réponse directe reste disponible, sans `Math.random`.
- Premier démarrage : `start`, puis `turn` avec `choice` (la clé) ou `question` ; conserver l’ID retourné.
- Après une interruption réseau incertaine : `resume` avant un nouveau tour. Ne jamais rejouer automatiquement un
  choix ou une surface.
- Rendre texte, compte de candidats, cartes, sources, boutons ; tout texte dynamique par `textContent`. Scores reçus
  comme chaînes, jamais recalculés. Absent affiché comme inconnu, pas zéro. Boutons guidés soumettent `choice` ;
  suivis directs soumettent `question`.
- Désactiver les anciens choix et l’envoi pendant une requête ; anciens messages lisibles mais inactifs.
- Mode direct : contexte lot/zone et priorité du lot conservés. Guidage : contexte non utilisé, signalé. `en` force
  le direct. `fr` ↔ `ar` conserve l’ID. Limites en points de code : 500/501 guidé, 1 000/1 001 direct.
- `maxlength` retiré ou porté à 2 000 unités UTF-16.

## Règles d’or : interdictions explicites

- Aucune donnée personnelle ou confidentielle vers un modèle local ou externe ; la garantie repose sur la vue
  constante, pas sur une regex.
- Aucun texte de visiteur, contexte, nom, source, identifiant, partie de classement ou brouillon envoyé à un modèle
  dans ce parcours.
- Aucun calcul ni choix de classement, surface, prix, délai, pénalité, seuil ou score par le modèle.
- Aucune attribution, approbation, signature, notification ou paiement sans confirmation humaine (BF18).
- Ne pas toucher `data/rassed/raw/`, ne pas ajouter de clé ou secret, ne pas journaliser texte/clé/identifiant
  sensible, ne pas affaiblir origine, authentification, quotas, rédaction ou frontière `contract.py`.

## Vérification

Commandes ciblées par unité (voir les VALIDATE du plan d’origine) :

```bash
cd platform && python -m pytest modules/dalila_conversation/tests app/tests/test_api_dalila_conversation.py -x -q -n auto
cd platform && python -m pytest modules/dalila_widget/tests app/tests/test_dalila_widget_wiring.py -x -q -n auto
cd platform && lint-imports
cd web && npm test -- tests/widget.test.ts tests/dalila-conversation.test.ts tests/dalila-conversation-screen.test.tsx
cd web && npm run typecheck
```

Aucun déploiement ni écriture en production. Les données de test sont synthétiques et les fournisseurs fictifs.
