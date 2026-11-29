# Observabilité

La plateforme produit des traces, des métriques et des journaux JSON par module, sans jamais y mettre de
texte, de donnée personnelle ni de clé. Les exportateurs sont **désactivés par défaut** : rien n'est envoyé
tant qu'on ne le demande pas. Aucun test ni démarrage normal n'exige un collecteur ou Jaeger.

## Ce qui est tracé

- **Requêtes HTTP** (API et voix) : un span `HTTP <méthode> <gabarit de route>`, ou `HTTP <méthode> unmatched`
  si aucune route ne correspond.
- **Appels de contrat** : chaque fonction publique d'un `contract.py` ouvre un span avec le module et
  l'opération. L'installation se fait une fois, dans le paquet `modules` (`modules/__init__.py`), qui est
  importé par tous les points de lancement (API, worker, voix, commandes) : aucun module n'a rien à déclarer.
- **Tâches Celery** : un span `task <nom>` ; le contexte de la trace traverse la file (en-têtes de la tâche).
- **Livraison d'événements** : un span `event deliver` ; le contexte est porté par l'événement.
- **Gardes de protection des données** (`GuardRunner`) : les travaux gardent l'identifiant de requête et le
  contexte de trace du fil qui les soumet.

## Ce qu'un span ou une ligne de journal contient, et ne contient jamais

Un span ne porte que ces attributs (liste fermée) : `afi.module`, `afi.operation`, `afi.outcome`, `error.type`
(nom de la classe seulement), `http.request.method`, `http.route`, `http.response.status_code`,
`afi.request_id`, `afi.task`, `afi.event`. Tout autre attribut est écarté.

Règles, en mots simples :

1. **Gabarits seulement.** La route est le gabarit (`/tenders/{id}`), jamais le chemin réel ; pas de chaîne de
   requête (URL), pas de corps de requête, pas d'argument ni de résultat d'une fonction.
2. **Identifiants fabriqués par le serveur.** `x-request-id` est toujours généré par le serveur : une valeur
   envoyée par le client n'est jamais reprise. Seul l'en-tête `traceparent`, validé, est lu.
3. **Noms bornés.** Les méthodes HTTP, les noms d'opération, de tâche et d'événement ont une longueur et un jeu
   de caractères bornés ; un nom hors limite devient `unmatched`, `unregistered` ou `unknown`.
4. **Pas de texte d'exception.** Seule la classe de l'erreur est notée (`error.type`) ; le statut ERROR n'a
   pas de description ; les exceptions ne sont pas enregistrées dans le span.

Aucun texte, aucune donnée personnelle, aucune clé n'atteint un span, un journal, une métrique ou un
exportateur. Les journaux des bibliothèques tierces (`uvicorn`, `celery`, etc.) ne sont émis **sans texte** :
seuls le nom du journal, le niveau, le module, l'événement, les identifiants et la classe d'erreur restent.
Les journaux de la plateforme (`modules`, `kernel`, `app`, `afi`) utilisent un gabarit constant.

Une ligne de journal JSON contient : `ts`, `level`, `logger`, `module`, `service`, `event` (fichier:ligne),
`message` (`null` pour un journal tiers), `request_id`, `trace_id`, `span_id` et, en cas d'erreur,
`error_type`. Le niveau se règle avec `AFI_LOG_LEVEL`.

## Suivre une requête

1. Lire `x-request-id` dans la réponse, puis chercher cette valeur (`request_id`) dans les journaux :
   `docker compose logs api | grep <identifiant>`.
2. Ou lancer avec `AFI_TELEMETRY_TRACES=console` : les spans s'affichent sur la sortie standard.
3. Ou lancer Jaeger, qui reçoit les traces par OTLP :

```bash
AFI_TELEMETRY_TRACES=otlp docker compose --profile observability up -d
```

puis ouvrir http://localhost:16686. Le service `jaeger` est un profil facultatif (`observability`), figé par
condensat, sans volume ; le point de terminaison est `OTEL_EXPORTER_OTLP_ENDPOINT` (défaut
`http://jaeger:4318`). Voir aussi `docs/docker.md`.

## Variables

| Variable | Défaut | Effet |
| --- | --- | --- |
| `AFI_LOG_LEVEL` | `INFO` | niveau des journaux |
| `AFI_TELEMETRY_TRACES` | `none` | `none`, `console` ou `otlp` |
| `AFI_TELEMETRY_METRICS` | `none` | `none`, `console` ou `otlp` |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | `http://jaeger:4318` | cible OTLP (HTTP) |

La télémétrie est configurée au démarrage de chaque point d'entrée (API, voix, worker).

## Métriques

| Métrique | Unité | Attributs |
| --- | --- | --- |
| `afi.contract.calls` (compteur) | `{call}` | `afi.module`, `afi.operation`, `afi.outcome` |
| `afi.contract.duration` (histogramme) | ms | `afi.module`, `afi.operation`, `afi.outcome` |
| `afi.http.server.requests` (compteur) | `{request}` | `http.request.method`, `http.route`, `http.response.status_code` |
| `afi.http.server.duration` (histogramme) | ms | `http.request.method`, `http.route`, `http.response.status_code` |
| `afi.task.runs` (compteur) | `{run}` | `afi.task`, `afi.outcome` |
| `afi.task.duration` (histogramme) | ms | `afi.task`, `afi.outcome` |

`afi.outcome` vaut `ok`, `error` ou `cancelled`. Une valeur hors limite devient `unmatched` (route),
`0` (statut hors 100-599) ou `unregistered` (tâche). Il n'y a pas de métrique de livraison d'événements.

## Lecture pour les pages d'administration

Le noyau garde en mémoire les derniers appels de contrat, champs bornés seulement, pour les pages d'administration
(`kernel.telemetry.recent`) :

- `recent_calls(module=None, limit=50)` : les derniers appels, du plus récent au plus ancien (ordre d'arrivée) ;
  chacun donne module, opération, résultat, classe d'erreur, durée en ms, fin, identifiant de requête et de
  trace. `limit` est borné à 200.
- `module_stats(module)` : nombre d'appels, nombre d'erreurs et p95 de la durée, sur les **200 derniers appels
  du module, dans ce processus**. Le p95 est calculé au rang le plus proche (*nearest rank*) ; il vaut `None`
  si la fenêtre est vide.
- `traced_modules()` : la liste triée des modules vus.

Ces chiffres sont calculés par le code, jamais par un modèle.

### Pages d'administration par module (#22)

Le module `admin_console` expose trois routes, réservées au rôle `super_admin` (aucune donnée métier, seulement
des mesures d'appels) :

- `GET /admin/modules` : tous les modules du registre (`modules/admin_console/registry.py`, comparé au disque
  par un test), avec appels, erreurs, p95, niveau de log et statut. Un module sans appel est `unknown`, jamais
  `healthy`. Tri : `failing`, `degraded`, `unknown`, `healthy`, puis nom.
- `GET /admin/modules/{module}?limit=` : la ligne du module et ses derniers appels (`limit` de 1 à 200 ;
  422 hors bornes, 404 si le module est inconnu). Seuls les champs bornés sont montrés : jamais d'arguments,
  de résultats ni de texte d'exception.
- `PUT /admin/modules/{module}/log-level` (corps `{"level"}`) : DEBUG, INFO, WARNING ou ERROR ; 422 sinon.

**Critère « en panne »** (calculé par le code) : `failing` si `calls >= 5` et `errors / calls >= 0,5` ;
`unknown` si `calls == 0` ; sinon `degraded` dès une erreur, `healthy` sans erreur. Moins de 5 appels ne
donnent donc jamais `failing`. Un résultat `cancelled` n'est pas une erreur.

**Niveau de log à chaud** : `kernel.telemetry.set_module_log_level` fixe `modules.<m>` et `afi.<m>` et mémorise
l'override ; `configure_logging` le réapplique, donc `configure_telemetry` ne l'écrase pas. Le changement est une
action humaine explicite ; il est consigné par un log structuré (module, niveau), sans entrée d'audit : à décider.

**Portée** : les chiffres sont ceux du **processus API seulement** (réponse `scope = "api_process"`, affichée à
l'écran). Le worker et la voix ne sont pas couverts, et un redémarrage remet les compteurs à zéro.

## Espaces de noms des journaux

Les journaux de la plateforme sont ceux dont le premier segment est `modules`, `kernel`, `app` ou `afi` : leur
message est un gabarit constant. Tout autre journal (bibliothèques tierces) est émis sans texte.

## Limites

- La fenêtre des derniers appels est **par processus** : l'API, le worker et la voix ont chacun la leur, et
  elle est perdue au redémarrage.
- Les fils d'exécution autres que ceux de `GuardRunner` ne reprennent pas le contexte : leurs spans sont
  **orphelins** (sans parent).
- Il n'y a **pas de span SQL ni de span de client HTTP**.
- La page 500 construite par Starlette hors du middleware ne porte **pas** d'en-tête `x-request-id`.
- Les traces et métriques d'un processus à l'arrêt brutal peuvent ne pas être exportées.
