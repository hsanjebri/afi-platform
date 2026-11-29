# dalila_widget

Canal public de Dalila : un widget embarquable (Web Component dans un Shadow DOM, chargé par une seule balise
`<script>`) et un point d'accès de compatibilité `POST /carte/chatbot` qui garde le format de l'ancien chatbot d'AFI.
Les autres modules n'utilisent que `contract.py`.

## Le port de conversation

`ConversationPort.answer(ConversationRequest) -> ConversationAnswer` : question, contexte de page (zone, lot, langue)
et canal en entrée ; texte, sources, questions de suivi, étiquette « provisoire » en sortie. Pour l'instant, un
répondeur déterministe (sans aucun modèle, `deterministic-v1`) bâti sur `dalila_tools` et `dalila_data` répond ; chaque
réponse est étiquetée provisoire. L'agent conversationnel prévu se branche plus tard sur le même port avec
`contract.use_conversation_port(port)` (`None` rétablit le répondeur déterministe) ; ce module n'importe pas cet agent.
La question est expurgée des données personnelles (`guards`) avant d'atteindre le port ; elle n'est jamais journalisée.

## Clés de site

- Format `dlw_<key_id>_<secret>` ; seul le sha256 de la clé complète est conservé. La clé complète n'est rendue qu'une
  fois, à l'émission.
- Une clé est liée à 1 à 20 origines (`scheme://host[:port]`, `https` sauf `localhost` et `127.0.0.1`). Une origine ne
  peut appartenir qu'à une seule clé active (rotation : révoquer puis émettre).
- Limite par minute et par clé : 1 à 600, par défaut `DALILA_WIDGET_DEFAULT_RATE_LIMIT` (30).
- Émission, révocation et indicateur `legacy_origin_only` passent par `contract.issue_site_key`,
  `revoke_site_key`, `set_legacy_origin_only` et la ligne de commande
  `python -m modules.dalila_widget issue|revoke|list`, exécutée là où la plateforme tourne. Aucune route HTTP ne crée,
  ne révoque ni ne liste les clés. Chaque changement est audité.

## Intégration

```html
<script src="https://<origine web>/widget.js" data-key="dlw_..." data-api="https://<origine api>"
        data-lang="fr" data-zone="12" defer></script>
```

Le contexte de la page se règle avec `Dalila.setContext({zone, lot, language})`.

## Format de l'ancien chatbot (`to_confirm`)

Aucun exemple n'existe dans le dépôt ; le format supposé est déduit des colonnes de la table de journal de l'ancien
chatbot. À confirmer par AFI avec une vraie requête et sa réponse.

- Requête : `{"question": str, "lang": str (optionnel), "session_id": str (optionnel)}` ; champs inconnus ignorés ;
  `lang` hors fr, ar, en vaut `fr`.
- Réponse 200 : `{"success": true, "answer": str, "lang": "fr"|"ar"|"en", "session_id": str|null}` ; l'étiquette
  provisoire est un préfixe localisé de `answer`.
- Refus : `{"success": false, "answer": "", "error": "<code>"}` avec le code HTTP correspondant.
- Clé `X-Dalila-Key` requise par défaut ; seule une clé marquée `legacy_origin_only` par un administrateur répond sur
  l'`Origin` seule, avec une limite plus stricte (par défaut 10 par minute).

## Réglages

Variables `DALILA_WIDGET_*` (environnement ou `.env`) :

| Variable | Défaut | Rôle |
| --- | --- | --- |
| `STORE` | `db` | `db` ou `memory` |
| `LIMITER` | `redis` | `redis` ou `memory` |
| `DEFAULT_RATE_LIMIT` | 30 | requêtes par minute et par clé |
| `LEGACY_ORIGIN_RATE_LIMIT` | 10 | requêtes par minute pour une clé `legacy_origin_only` |
| `MAX_BODY_BYTES` | 8192 | taille maximale du corps d'une requête |
