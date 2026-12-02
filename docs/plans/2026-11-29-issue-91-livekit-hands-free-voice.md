# Plan #91 — Rassed : voix mains libres du DG (LiveKit) — « Part of #91 »

Branche : `issue-91-rassed-livekit-hands-free-voice-for-the`. Les rulings 91-N sont dans `docs/AUDIT_LOG.md`.

## Objectif
Remplacer le push-to-talk par une session LiveKit mains libres pour le Directeur Général : même agent de
briefing (`proc_assistant.brief`), interruption, repli texte quand l'audio échoue. Tout reste faisable au texte.

## Interdits (règles d'or)
- Aucun niveau (`level`) venant du client ; niveau de session fixé côté code : `confidential`.
- Aucun audio ni transcription vers un moteur externe par défaut ; aucun transcript journalisé ni persisté.
- La voix ne prépare aucun brouillon ni action : la requête de briefing ne contient que `question` (BF18).
- Le niveau d'une réponse n'est abaissé que par le code, après `guards.scan_outbound` sur le texte exact ;
  en cas de doute (fail-closed) le texte est affiché, pas parlé.
- Pas de clé dans le repo ; pas de modification de `data/rassed/raw/` ; pas d'import inter-modules hors `contract.py`.

## Unités (5 vagues)
| Vague | Unités |
| --- | --- |
| W1 inference | U1 tâche `voice.transcribe_local` (`local_only`, aucun modèle local activé), U2 garde de parole `decide_speakable` |
| W2 voice | U3 session mains libres (`run_hands_free_room`), U4 responder = agent de briefing, U5 adaptateur LiveKit |
| W3 jeton / route | U6 `mint_session_token`, U7 `POST /voice/session` (DG seulement, `no-store`) |
| W4 app | U8 composition du worker (room `rassed-dg-*` seulement) |
| W5 web | U9 dépendances, U10 machine d'états, U11 adaptateur + proxy, U12 messages fr/ar, U13 panneau |
| — | U14 rulings, docs, CI |

## Comportement
- **Session** : le DG demande un jeton court (600 s), qui permet de publier le micro seulement. Le worker n'admet
  que le DG, dans une room `rassed-dg-*`, un seul participant.
- **Écoute** : fin d'énoncé après 700 ms de silence, coupure à 30 s.
- **Parole** : une réponse n'est parlée que si `decide_speakable` l'accepte (aucun finding, tout nombre/date du
  texte présent dans les valeurs connues). Sinon elle est affichée avec la raison « affiché, non parlé ».
- **Interruption** : parole du DG pendant la réponse, ou bouton : file audio vidée, état `interrupted`, à tout moment.
- **Repli** : toute erreur audio => message `fallback_text`, micro dépublié, déconnexion. La zone de texte et les
  trois commandes fonctionnent toujours.

## Ruling provisoire 91-9
Aucun moteur de transcription local n'existe dans le dépôt. L'écoute continue ne part donc pas vers un moteur
externe : tant qu'un moteur local n'est pas déployé, la question parlée échoue (`NoModelAvailable`) et le panneau
bascule en texte. Alternative écrite : envoyer l'audio au moteur externe au niveau #61 (`public`) ; non retenue.

## Reste à faire après ce PR (« Part of #91 »)
- déployer un moteur de transcription local ;
- vérifier sa qualité en derja ;
- faire la vérification orale en direct.

## Vérification
`cd platform && lint-imports && python -m pytest -x -q` puis `cd web && npx vitest run`.
