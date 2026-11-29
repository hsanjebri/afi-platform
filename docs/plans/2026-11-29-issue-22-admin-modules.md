# Plan #22 — pages d'administration par module (appels, erreurs, p95, niveau de log)

Issue : [#22](https://github.com/hsanjebri/afi-platform/issues/22) · `ops` / `platform` / wave 3 · item S2-04.

But : repérer un module en panne depuis la console. Chaque module affiche ses derniers appels, ses erreurs,
son p95 et son niveau de journal, réglable à chaud par un super administrateur.

## Décisions de conception

- Nouveau module `modules/admin_console` (`contract.py`, `service.py`, `registry.py`, `adapters/http.py`).
  `kernel/telemetry` garde les primitives (fenêtre d'appels, statistiques, niveaux de journal).
- Le registre est la constante `MODULE_NAMES` de `admin_console/registry.py` : tous les dossiers de
  `modules/` qui exposent un `contract.py`, **y compris `admin_console` lui-même**. Un test compare la
  constante au glob du disque : un module oublié fait échouer le test.
- Un module sans appel est affiché avec le statut `unknown` (jamais `healthy`).
- Critère « en panne », calculé par code et jamais par un modèle : `status = "failing"` si
  `calls >= MIN_CALLS (5)` **et** `errors / calls >= ERROR_RATE_THRESHOLD (0.5)`.
  `calls == 0` → `unknown`. `0 < calls < 5` → `degraded` s'il y a au moins une erreur, sinon `healthy`,
  jamais `failing`. `errors > 0` sous le seuil → `degraded`. Constantes nommées, testées aux bornes.
- Niveau de journal : `set_module_log_level` fixe `modules.<m>` **et** `afi.<m>` ; l'override est mémorisé
  dans le noyau et réappliqué par `configure_logging` (sinon `configure_telemetry` l'écrase au démarrage).
  Niveaux acceptés : `DEBUG`, `INFO`, `WARNING`, `ERROR`.
- Périmètre honnête : données du processus API seulement (fenêtre de 200 appels, en mémoire, perdue au
  redémarrage). L'API renvoie `scope="api_process"` et l'écran l'affiche. Worker et voix ne sont pas
  couverts ; la documentation et le PR le disent, sans le prétendre.
- Le changement de niveau est une action humaine explicite (`super_admin`), avec confirmation à l'écran ;
  aucune décision automatique. Un journal structuré (module, niveau, `request_id`) est écrit ; aucune
  entrée d'audit n'est inventée (question ouverte du PR).
- Aucun appel à un modèle externe. Aucune clé dans le dépôt. `data/rassed/raw/` n'est pas touché.

Alternatives écartées : étendre `identity` (hors sujet) ; routes dans `app/` (viole « une route traduit
HTTP vers `contract.py` ») ; Grafana/Prometheus (standard du marché, mais exporteurs désactivés par défaut
et ne répond pas à « repérable depuis la console »).

## Ordre d'atterrissage

Chaque unité est un commit `<module>: … (#22)`.

### 0. Fichier de plan
`docs/plans/2026-11-29-issue-22-admin-modules.md`.

### 1. Noyau : niveau de journal à chaud
Fichiers : `platform/kernel/telemetry/logs.py`, `platform/kernel/telemetry/__init__.py`, tests.

Contrat :
- `LogLevel = Literal["DEBUG","INFO","WARNING","ERROR"]` ;
- `set_module_log_level(module, level)` — `ValueError` si le niveau est invalide ou si le nom ne respecte
  pas `^[a-z][a-z0-9_]*$` ;
- `module_log_level(module) -> LogLevel` — niveau effectif de `modules.<m>`.

Tests `kernel/tests/test_telemetry_log_level.py` : les deux espaces de noms, chaque niveau autorisé, niveau
invalide refusé, module voisin intact, handlers intacts, override conservé après un nouveau
`configure_logging`, nom de module invalide refusé. Une fixture restaure les niveaux et les overrides.

### 2. Module `admin_console`
Fichiers : `platform/modules/admin_console/{__init__,contract,service,registry}.py`,
`adapters/http.py`, `tests/` ; `modules.admin_console` ajouté à la liste `independence` de
`platform/pyproject.toml`.

Contrat (Pydantic, gelé) :
- `ModuleStatus = Literal["unknown","healthy","degraded","failing"]` ;
- `ContractCallView(module, operation, outcome, error_type, duration_ms, ended_at, request_id, trace_id)`
  — rien d'autre : ni arguments, ni résultats, ni texte d'exception ;
- `ModuleAdminRow(module, calls, errors, p95_ms, window, log_level, status)` ;
- `ModuleAdminDetail(row, recent)` ;
- `ModuleAdminList(scope="api_process", rows)` ;
- `list_modules()` : tous les `MODULE_NAMES`, triés failing, degraded, unknown, healthy puis nom ;
- `module_detail(module, limit=50)` : `UnknownModule` hors registre, `limit` bornée 1–200 par le noyau ;
- `set_log_level(module, level) -> ModuleAdminRow` ;
- `health()`.

Routes : `GET /admin/modules`, `GET /admin/modules/{module}?limit=`,
`PUT /admin/modules/{module}/log-level` (corps `{level}`). 404 module inconnu, 422 niveau invalide.

Tests, un fichier par comportement : registre vs disque, règle de statut aux bornes, bornes des
statistiques, module à zéro appel listé, bornes de `limit`, module inconnu, aucun champ hors
`ContractCallView`, changement de niveau.

### 3. Accès et câblage de l'application
Fichiers : `platform/app/api.py`, `platform/app/access.py`, `platform/app/tests/test_access.py`,
`platform/app/tests/test_api_admin_console.py`.

Trois entrées `POLICY` réservées à `super_admin` ; `admin_console` ajouté à `MODULES`,
`_HEALTH_MODULES`, `LITERAL_MATRIX` et à la liste `_HEALTH` du test. La matrice littérale et
`test_policy_covers_every_route_exactly` restent la preuve que chaque route est couverte.

### 4. Écran web
Fichiers : `web/app/[locale]/(admin)/admin/modules/page.tsx`,
`web/components/admin/module-table.tsx`, `web/components/admin/module-detail.tsx`,
`web/lib/admin-modules.ts`, clés dans `web/messages/fr.json` et `ar.json`, lien depuis
`web/app/[locale]/(admin)/admin/page.tsx`.

Le calcul du statut reste côté API ; le web ne fait qu'afficher. Le sélecteur de niveau est une action
explicite avec confirmation. Tests `web/tests/admin-modules.test.tsx` : tri failing d'abord, module à
zéro appel en « inconnu », p95 `null` affiché « — », parité des clés fr/ar, badge failing visible.

### 5. Documentation
`docs/observability.md` : section « Lecture pour les pages d'administration » complétée (routes,
critère failing, limites de portée, niveau de log).

## Ce qui peut casser en silence

- Module sans appel absent de la liste → faux « tout va bien ». Tests registre + zéro appel.
- Niveau changé sur `modules.<m>` seulement → `afi.<m>` inchangé ; `configure_telemetry` réinitialise
  l'override. Tests sur les deux espaces et sur un nouveau `configure_logging`.
- `POLICY` oublié → `DENY` pour tout le monde ; trop large → fuite aux autres rôles.
- Nouveau module absent de `independence` ou de `MODULES`/`_HEALTH_MODULES` → lint-imports ou test
  d'accès rouge.
- Fenêtre en mémoire : redémarrage = statistiques à zéro ; worker et voix invisibles ; p95 sur les
  200 derniers appels, pas sur une durée.
- Sept modules (`agent`, `dalila_study`, `dalila_tools`, `grounding`, `proc_conversation`,
  `proc_legal_assistant`, `proc_preparation`) n'ont pas de `/health/{m}` : hors périmètre, à signaler.
- Tests de niveau de journal qui fuient l'état global : restaurer dans une fixture.
- `kata search` en échec (daemon) : vérifier un doublon avant `kata create`.
