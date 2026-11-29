# Langfuse auto-hébergé (#20)

Langfuse montre les appels aux modèles (tâche, modèle, jetons, coût, latence, issue) et, **seulement quand la
porte l'autorise**, le texte déjà rédigé de la requête et de la réponse. Rien n'est envoyé hors de la machine :
la pile Langfuse tourne dans Compose. Désactivé par défaut ; la pile par défaut ne change pas.

## Démarrer

1. Dans `.env`, remplir avec `openssl rand -hex 32` : `LANGFUSE_NEXTAUTH_SECRET`, `LANGFUSE_SALT`,
   `LANGFUSE_ENCRYPTION_KEY`, `LANGFUSE_POSTGRES_PASSWORD`, `LANGFUSE_CLICKHOUSE_PASSWORD`,
   `LANGFUSE_MINIO_PASSWORD`, `LANGFUSE_REDIS_AUTH`. Vides, les services refusent de démarrer.
2. `docker compose --profile langfuse up -d` : six services (web, worker, postgres, clickhouse, redis, minio).
   L'interface est sur http://localhost:3100 (`LANGFUSE_HOST_PORT`), liée à 127.0.0.1.
3. Dans l'interface : créer le compte, l'organisation et un projet, puis une paire de clés d'API.
4. Dans `.env` : `LANGFUSE_ENABLED=true`, `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` (`LANGFUSE_HOST` vaut
   `http://langfuse-web:3000` dans Compose). Redémarrer `api`, `worker` et `voice`.

Désactivé (`LANGFUSE_ENABLED=false`, le défaut) : aucune tâche planifiée, aucune connexion, aucun texte capturé.

## Ce qui part, et ce qui ne part pas

Le texte n'est exporté que si **tout** est vrai : niveau au plus `internal`, destination non locale, aucune
personne ni valeur connue déclarée dans la requête, et aucune donnée personnelle détectée après rédaction.
Sinon seules les métadonnées partent, avec le motif (`level_too_high`, `known_values_present`,
`output_withheld`...). Les textes restent dans `inference.trace_payloads` jusqu'à la livraison, puis sont
supprimés ; au plus `LANGFUSE_PAYLOAD_TTL_HOURS` heures sinon.

## Limites connues

- Un nom ou une référence **non déclarés** comme connus dans la requête ne sont pas détectables : seuls les
  e-mails, téléphones et autres motifs sont repérés. Déclarer `known` reste la règle.
- Les compteurs `dropped_rows` et `lost_rows` (événement `afi.meter.status`) sont **par processus** : ils
  repartent à zéro au redémarrage. L'export planifié rapporte seulement ceux du worker ; les pertes de l'API
  et de la voix ne lui sont pas visibles.
- Langfuse n'est jamais une dépendance des autres services : s'il est arrêté, les appels continuent, et la
  livraison reprend (fenêtre `LANGFUSE_LOOKBACK_HOURS`).

## Notes d'exploitation

- Compose lit toutes les variables du fichier même pour un profil inactif : un `${VAR:?}` casserait la pile
  par défaut. Les secrets valent donc vide par défaut et chaque conteneur vérifie le sien à l'entrée.
- `HOSTNAME=0.0.0.0` sur web et worker : sans lui, les serveurs écoutent sur le nom du conteneur seulement et
  le contrôle de santé local échoue.
- Le worker attend web (sain) : web applique les migrations.
- **Effacement** : `docker compose down -v` efface aussi les volumes Langfuse (`langfuse_*`), traces comprises,
  même sans le profil. Pour tout arrêter en gardant les traces : `docker compose down` sans `-v`.
