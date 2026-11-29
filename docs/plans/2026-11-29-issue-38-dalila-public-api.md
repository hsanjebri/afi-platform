# Dalila : API publique, clés d'intégrateur, SDK et serveur MCP

- **Issue :** #38 (features · dalila · wave-3)
- **Plan item :** D2-02 · phase 2 · wave 3
- **Base :** `a388ef4`
- **Modules touchés :** `identity`, `kernel`, `dalila_api` (nouveau), `dalila_widget`, `app`
- **Date :** 2026-11-29

## Contexte

Dalila n'est aujourd'hui joignable que par le widget public (`X-Dalila-Key` lié à un `Origin`) et par les routes
visiteur `/dalila/conversation*`, sans clé. Un intégrateur externe n'a ni identité propre, ni quota, ni contrat
stable. `identity.authenticate_api_key` lève `NotImplementedError` (`modules/identity/service.py:103`) et aucune
route SSE, aucun SDK, aucun serveur MCP n'existe.

Le présent plan livre : une clé par intégrateur limitée par domaine et par débit, REST + SSE, une spec OpenAPI
figée, deux SDK minces et un serveur MCP en lecture/conversation seule. Les faits (dates, seuils, `retry_after`,
scores) restent produits par le code ; aucun jeton brut du modèle ne sort.

## Décisions figées

| # | Décision | Pourquoi | Alternative écartée |
|---|---|---|---|
| D1 | « Domaine » = noms d'hôte autorisés portés par la clé (`IntegratorPolicy.domains`). Si `Origin` est présent il doit correspondre exactement après normalisation ; absent, il n'est accepté que si `allow_no_origin=True` (SDK serveur). L'`Origin` n'est jamais une identité ni un seau de débit : la clé l'est. | L'issue ne définit pas « domaine » ; le domaine fonctionnel existe déjà via `scopes`. Une correspondance par suffixe laisserait passer `evil-afi.tn`. | `scopes` comme « domaine » : conservé en plus, pour `converse`/`stream`/`mcp`, mais ce n'est pas la restriction d'origine. |
| D2 | Transport de la clé : `Authorization: Bearer dik_<id>_<secret>`, distinct de `X-Dalila-Key` du widget. | Deux systèmes de clés ne doivent pas se mélanger ; le widget reste inchangé. | Réutiliser `X-Dalila-Key` : collision de politiques et de quotas. |
| D3 | SSE : `stream` appelle `converse` **entier** (porte de grounding comprise) puis découpe le texte validé en évènements. Aucun flux de jetons du modèle. | Règle d'or : les mots viennent du LLM, les faits du code ; un jeton brut contournerait la porte. | Streaming brut du modèle : refusé. |
| D4 | Les routes existantes `/dalila/conversation*` restent publiques et inchangées (widget/visiteur). Le quota intégrateur ne s'applique qu'à `/v1/dalila/*`. | Hors périmètre de l'issue ; le visiteur n'a pas de clé. | Fermer ces routes : casse le widget et le parcours visiteur. |
| D5 | Clés émises par CLI (`python -m modules.identity issue-api-key`), jamais par une route publique. Secret ≥ 32 octets aléatoires, seul le SHA-256 est stocké, comparaison en temps constant, message d'erreur unique. | Aucune route d'émission ne doit exister ; le secret ne doit jamais être rejouable. | Endpoint admin : surface d'attaque supplémentaire. |
| D6 | Limiteur partagé déplacé dans `kernel/ratelimit.py`, ré-importé par le widget. | `dalila_api` ne peut pas importer l'interne de `dalila_widget` (import-linter) ; une seule implémentation. | Deux copies : divergence des fenêtres et du fail-closed. |
| D7 | Types des SDK générés depuis la spec OpenAPI committée ; client mince écrit à la main. | La dérive spec ↔ SDK est testée ; le SSE ne se génère pas utilement. | SDK 100 % généré (openapi-generator) : ne couvre pas SSE. |
| D8 | Serveur MCP : trois outils de lecture/conversation (`dalila_converse`, `dalila_resume`, `dalila_forget`), clé via `DALILA_API_KEY` (stdio) ou `Authorization` (HTTP), même `authorize` que REST. | Aucun chemin parallèle d'autorisation ni d'écriture (BF18). | Outils d'écriture/notification : interdits par les règles d'or. |

## Ordre d'atterrissage

U0 plan → U1 identity → U2 kernel/ratelimit → U3 `dalila_api` (contrat + service) → U4 REST/SSE + câblage →
U5 spec OpenAPI figée → U6 SDK Python/TS → U7 MCP → U8 documentation.

## U1 — `identity` : clés d'intégrateur

Contrat : `IntegratorPolicy` (gelé, `extra="forbid"` ; 1 à 20 domaines normalisés, `allow_no_origin`,
`rate_per_minute` 1..6000, `scopes`), `ApiClient.policy` optionnel, `IssuedApiKey`,
`issue_api_key`, `authenticate_api_key`, `revoke_api_key`. Révocation idempotente. Tests aux bornes :
0/1/6000/6001 requêtes par minute, 20/21 domaines, domaines vides, hash seul en base, clé absente des
`repr`/logs/erreurs. `PLANNED` devient vide et le test paramétré correspondant est supprimé (un paramétrage
vide serait un skip interdit par `AFI_TESTS_FORBID_SKIPS=1`).

## U2 — `kernel/ratelimit.py`

Fenêtre fixe de 60 s alignée sur l'époque, `MemoryLimiter` et `RedisLimiter`, `retry_after` ≥ 1, échec Redis
⇒ refus (fail closed). Les tests du widget restent verts.

## U3 — `modules/dalila_api`

`authorize` dans un ordre fixe : clé → domaine → portée → débit. Seau = `client.id`. Préfixe d'isolation du
`device_id` par intégrateur : un intégrateur ne peut ni reprendre ni effacer la conversation d'un autre.
`stream` : `meta` → `delta` → `reply` → `done`, `error` typé en cas d'interruption, sans trace ni secret.
Tests : domaines, ordre des contrôles, quota aux bornes, isolation, porte de grounding, absence de secret.

## U4 — REST + SSE

`POST /v1/dalila/conversation`, `POST /v1/dalila/conversation/resume`,
`DELETE /v1/dalila/conversation/{id}`, `POST /v1/dalila/conversation/stream`. Statuts 401 (clé), 403
(domaine/portée), 429 + `Retry-After`, 422 (Pydantic), 503 (limiteur indisponible) ; jamais 500 pour un échec
modèle. `security_schemes` : `HTTPBearer`. La matrice `app/access.py` liste les routes `PUBLIC` ; la clé est
contrôlée dans le module, comme pour le widget.

## U5 — Spec OpenAPI figée

`platform/scripts/export_dalila_openapi.py` construit une sous-application qui ne porte que le routeur
`dalila_api` ; `sdk/openapi/dalila-public.json` est committé. Test de dérive : la spec committée égale celle
régénérée ; aucun chemin staff.

## U6 — SDK Python et TypeScript

Types générés depuis la spec (`datamodel-code-generator` pour Python, `openapi-typescript` pour TypeScript) et
client mince écrit à la main : `converse`, `resume`, `forget`, `stream()`, `RateLimited(retry_after)`. Tests :
appel réel via `httpx.ASGITransport`, 401, 429, flux complet, flux coupé ; côté TypeScript, `fetch` simulé avec
les trames de la spec. `app/tests/test_sdk_drift.py` régénère les types et compare.

## U7 — Serveur MCP

`modules/dalila_api/adapters/mcp.py` et `python -m modules.dalila_api mcp`. Trois outils seulement, tous
derrière `contract.authorize` : mêmes règles de domaine, de portée et de débit que REST (même seau).

## U8 — Documentation et « fait »

`docs/dalila-public-api.md` (émission par CLI, en-tête, codes, SSE, SDK, MCP) et les variables sans valeur dans
`.env.example`. Preuve de « fait » : un intégrateur externe appelle Dalila avec sa propre clé (test U4).

## Interdits vérifiés

- Aucun délai, plafond de débit, `retry_after`, seuil ou score produit par un LLM.
- Aucun jeton brut du modèle ; seul le texte validé par la porte sort.
- Aucune clé réelle dans le dépôt, les fixtures, les logs, l'audit ou les erreurs (clés de test générées).
- Aucun outil MCP ni route qui attribue, approuve, signe, notifie ou paie (BF18).
- Aucune route publique d'émission ; aucun import entre modules hors `contract.py` ; `data/rassed/raw/` intact.

## Risques connus

- `Origin` non fiable côté serveur : jamais une identité ni un seau.
- Routes visiteur existantes hors quota intégrateur (décision D4, signalée en PR).
- Sans préfixe d'isolation, un intégrateur lirait les conversations d'un autre.
- Dérive spec ↔ SDK ↔ MCP : seuls les tests de dérive la détectent ; ils ne sont pas skippés.
- `ApiClient.policy` optionnel : une politique absente refuse (fail closed), elle n'autorise pas.
