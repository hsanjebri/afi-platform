# dalila_api — la surface d'intégration de Dalila

Un intégrateur externe appelle Dalila avec sa propre clé, limitée par domaine et par débit.

- Clé : `Authorization: Bearer dik_<id>_<secret>`, émise par `python -m modules.identity issue-api-key`.
  Seul le SHA-256 du secret est stocké ; la clé n'est montrée qu'une fois.
- Ordre des contrôles (fixe) : clé → domaine (`Origin` ou absence autorisée) → portée → débit. Le seau de débit
  est l'identifiant du client, jamais l'IP ni l'`Origin`.
- REST : `POST /v1/dalila/conversation`, `POST /v1/dalila/conversation/resume`,
  `DELETE /v1/dalila/conversation/{id}`, `POST /v1/dalila/conversation/stream` (SSE).
- SSE : `converse` est exécuté en entier (porte de grounding comprise), puis le texte validé est découpé en
  évènements `meta` → `delta` → `reply` → `done`. Aucun jeton brut du modèle ne sort.
- Isolation : le `device_id` d'un intégrateur est haché avec son identifiant client ; un intégrateur ne peut ni
  reprendre ni effacer la conversation d'un autre.
- MCP : `python -m modules.dalila_api mcp` expose `dalila_converse`, `dalila_resume`, `dalila_forget`, tous
  derrière le même `authorize` (aucun chemin parallèle).

Aucun outil ni route n'attribue, n'approuve, ne signe, ne notifie ou ne paie : l'API ne fait que converser (BF18).
