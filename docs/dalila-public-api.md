# API publique de Dalila — intégrateurs, SDK et MCP

Dalila s'adresse aux intégrateurs externes par une API REST + Server-Sent Events, deux SDK minces et un serveur
MCP. Chaque intégrateur a sa clé, limitée par domaine et par débit. L'API ne fait que converser : elle n'attribue,
n'approuve, ne signe, ne notifie et ne paie jamais (BF18). Les faits (étapes, lots, textes de repli) viennent du
code ; seul le texte validé par la porte de grounding est renvoyé.

## 1. Émettre une clé (CLI seulement)

Aucune route n'émet de clé.

```bash
python -m modules.identity issue-api-key \
  --name "Intégrateur ACME" \
  --domain acme.example \
  --rate-per-minute 120 \
  --by super-admin-id
```

La clé s'affiche **une seule fois** : `dik_<id>_<secret>`. Seul le SHA-256 du secret est stocké. Options :

- `--domain` (répétable, 1 à 20) : noms d'hôte autorisés, normalisés en minuscules, sans schéma ni port.
- `--allow-no-origin` : pour un SDK serveur qui n'envoie pas d'`Origin`.
- `--rate-per-minute` : 1 à 6000 (défaut 60).
- `--scope` (répétable) : `conversation` par défaut ; `mcp` pour un usage MCP dédié.

Révocation immédiate et idempotente :

```bash
python -m modules.identity revoke-api-key --key-id <id> --by super-admin-id
```

## 2. Appeler en REST

```http
POST /v1/dalila/conversation
Authorization: Bearer dik_<id>_<secret>
Origin: https://acme.example
Content-Type: application/json

{"device_id": "device-0123456789ab", "text": "bonjour"}
```

Routes :

| Méthode | Chemin | Corps | Réponse |
|---|---|---|---|
| POST | `/v1/dalila/conversation` | `ConverseRequest` | `ConverseReply` |
| POST | `/v1/dalila/conversation/resume` | `ResumeRequest` | `ConverseReply` (aucun appel modèle) |
| DELETE | `/v1/dalila/conversation/{id}` | en-tête `X-Device-Id` | `204` |
| POST | `/v1/dalila/conversation/stream` | `ConverseRequest` | `text/event-stream` |

Codes : `401` (`no_key`, `bad_key`), `403` (`wrong_domain`, `missing_origin`, `scope`), `429` avec en-tête
`Retry-After` (calculé par le code), `422` (corps Pydantic invalide, champs en trop refusés), `503` (limiteur ou
réponse indisponible). Jamais de `500` pour un échec modèle : le contrat répond par un texte écrit par le code.

L'`Origin`, quand il est présent, doit correspondre exactement à un domaine de la clé (pas de suffixe trompeur).
Il n'est jamais une identité ni un seau de débit : le seau est l'identifiant du client.

## 3. SSE

`POST /v1/dalila/conversation/stream` exécute `converse` **en entier** (porte de grounding comprise), puis rejoue
le texte validé :

```
event: meta
data: {"conversation_id":"…","step":"governorate","simulated":false}

event: delta
data: {"text":"Choisissez un "}

event: reply
data: {"conversation_id":"…","step":"governorate","text":"…", …}

event: done
data: {"conversation_id":"…"}
```

En-têtes : `Cache-Control: no-store`. Une coupure en cours de flux se termine par `event: error` avec un code
(`stream_failed`), sans trace ni texte utilisateur. Aucun jeton brut du modèle ne sort.

## 4. SDK

### Python (`sdk/python`)

```python
import os

from dalila_client import DalilaClient, RateLimited

with DalilaClient(os.environ["DALILA_API_KEY"], origin="https://acme.example") as sdk:
    reply = sdk.converse({"device_id": "device-0123456789ab", "text": "bonjour"})
    for event in sdk.stream({"device_id": "device-0123456789ab", "text": "bonjour"}):
        ...
```

La clé vient de l'argument ou de `DALILA_API_KEY`. `RateLimited.retry_after` porte la valeur calculée par Dalila.
Les modèles (`dalila_client/models.py`) sont générés depuis `sdk/openapi/dalila-public.json` :

```bash
python platform/scripts/generate_dalila_sdk.py
```

### TypeScript (`sdk/typescript`)

```ts
import { DalilaClient, RateLimited } from "./src/client.js";

const sdk = new DalilaClient({ origin: "https://acme.example" }); // apiKey ou DALILA_API_KEY
const reply = await sdk.converse({ device_id: "device-0123456789ab", text: "bonjour" });
for await (const event of sdk.stream({ device_id: "device-0123456789ab", text: "bonjour" })) { ... }
```

`npm run generate` régénère `src/models.ts` depuis la même spec ; `npm test` lance les tests.

## 5. Serveur MCP

```bash
python -m modules.dalila_api mcp --transport stdio          # clé dans DALILA_API_KEY
python -m modules.dalila_api mcp --transport streamable-http # clé dans Authorization: Bearer
```

Trois outils seulement, tous en lecture/conversation : `dalila_converse`, `dalila_resume`, `dalila_forget`. Ils
passent par le même `authorize` que REST : mêmes domaines, mêmes portées, même seau de débit. Le schéma d'entrée
refuse les champs en trop. Aucun outil d'écriture, d'attribution, d'approbation, de signature, de notification ou
de paiement n'existe.

## 6. Variables d'environnement

Voir `.env.example` : `DALILA_API_KEY` (côté client uniquement), `DALILA_API_LIMITER`,
`DALILA_API_STREAM_CHUNK_CHARS`. Aucune clé n'est écrite dans le dépôt.

## 7. Isolation et confidentialité

Le `device_id` d'un intégrateur est haché avec son identifiant client avant d'atteindre la mémoire de dialogue :
un intégrateur ne peut ni reprendre ni effacer la conversation d'un autre. Les données personnelles sont retirées
en aval avant tout appel modèle ; les textes utilisateur ne sont jamais renvoyés dans les évènements ni les
journaux.
