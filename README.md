# AFI Platform — Dalila et Rassed

Monorepo de la plateforme commune de l'équipe pour l'AFI (Agence Foncière Industrielle), hackathon
Agentic. Un seul monolithe Python modulaire (`platform/`) sert deux produits :

- **Rassed** : co-pilote marchés publics. Suit chaque appel d'offres, alerte avant l'expiration des
  offres (J120), explique la réglementation avec citations, calcule les pénalités et utilise la
  recherche opérationnelle pour dire à la Direction générale quoi traiter en premier.
- **Dalila** : produit de l'équipe partageant la même plateforme (modules communs, application
  mobile et widget développés par les coéquipiers).

> **Règles d'or**
> - Les faits viennent du code, les choix des modèles de décision, les mots du LLM : délais,
>   pénalités, seuils et scores de risque ne sont **jamais** produits par un LLM.
> - L'agent prépare, l'humain décide : aucune attribution, approbation, signature, notification ou
>   paiement sans confirmation humaine explicite (BF18).
> - Les données confidentielles ne partent jamais vers un modèle externe ; les données personnelles
>   sont retirées avant tout appel de modèle ; aucune donnée métier ni clé d'API dans git.

## Arborescence

```
platform/              monolithe Python 3.12 / FastAPI (Dalila + Rassed)
  pyproject.toml       dépendances, tests, règles d'import (import-linter)
  Dockerfile           image commune api + worker
  app/                 points d'entrée : api.py, worker.py, voice.py (+ cli.py : commande `rassed`)
  kernel/              configuration, base de données, bus d'événements, télémétrie, santé
  modules/             un dossier par module (voir « Règles des modules »)
    inference/ language/ voice/ retrieval/ guards/ identity/ audit/   modules communs (ébauches)
    insights/          vues de tableau de bord (ébauche)
    proc_importers/    import des Excel AFI
    proc_rules/        seuils, délais, pénalités (catalogue YAML)
    proc_legal/        textes juridiques et recherche (ébauche)
    proc_contracts/    AO, lots, événements, alertes
    proc_or/           chemin critique, risque d'expiration (Monte Carlo), ordonnanceur, « et si »
  scripts/or_demo.py   démo RO (AO 10, 11, 12)
web/app/(rassed)/      écrans Next.js de Rassed ; (dalila)/ et (admin)/ réservés
mobile/  widget/       espaces réservés (coéquipiers)
data/rassed/           données AFI : rules/ et scripts/ versionnés ; raw/, clean/, DATA_NOTES.md hors git
data/dalila/           espace réservé (hors git)
eval/                  jeux de test et scripts de métriques
docker-compose.yml     PostgreSQL (pgvector) + Redis + api + worker
```

## Installation

Prérequis : Python 3.12 (le plus simple avec [uv](https://docs.astral.sh/uv/)), Docker.

```bash
uv venv --python 3.12
uv pip install -e "platform[dev]"
source .venv/bin/activate              # Windows : .venv\Scripts\activate
cp .env.example .env                   # adapter le mot de passe ; aucune clé d'API dans le dépôt
```

## Démarrage

**Tout dans Docker** (base, cache, API, worker) :

```bash
docker compose up -d --build           # API sur http://localhost:8000 (API_HOST_PORT pour changer)
docker compose logs -f api worker
```

**Développement local** (base et cache dans Docker, API sur la machine, rechargement à chaud) :

```bash
docker compose up -d postgres redis    # PostgreSQL sur le port hôte 5433, Redis sur 6379
uvicorn app.api:app --app-dir platform --reload
```

Puis ouvrir http://localhost:8000 (redirige vers la documentation interactive `/docs`).

| Point d'entrée | Commande |
| --- | --- |
| API | `uvicorn app.api:app --app-dir platform` |
| Worker | `cd platform && celery -A app.worker worker -B` (-B : alertes chaque jour à 07:00, heure de Tunis) |
| Voix (ébauche) | `uvicorn app.voice:app --app-dir platform --port 8001` |
| CLI Rassed | `rassed import-afi`, `rassed alerts`, `rassed record-step`, `rassed or-demo 10 11 12`, `rassed or-backtest` |

## Données Rassed

Les fichiers de l'AFI sont **confidentiels et hors git** ; ils se partagent au sein de l'équipe et se
placent ainsi :

```
data/rassed/raw/suivi_ao_2026.xlsx            tableau de suivi des AO 2026
data/rassed/raw/plan_previsionnel_2026.xlsx   plan prévisionnel annuel
data/rassed/raw/penalites_retard.docx         note sur les pénalités de retard
data/rassed/clean/tenders_2026.json           produit par l'import (une ligne par lot)
data/rassed/clean/plan_2026.json
data/rassed/DATA_NOTES.md                     colonnes, constats, données manquantes
```

```bash
rassed import-afi                      # charge data/rassed/clean dans PostgreSQL (schéma proc_contracts)
rassed import-afi --from-raw           # régénère d'abord clean/ depuis les Excel (raw/ n'est jamais modifié)
rassed or-demo 10 11 12                # chemin critique, risque, planning, « et si » (--json : sans base)
rassed alerts --as-of 2026-11-28       # alertes actives (J120, J60 / J120 − 45 / J90, art. 72)
rassed or-backtest 1 2 3 4 5 --as-of 2026-07-15 [--board-session 2026-09-24]   # rejeu sans regard vers l'avenir
rassed record-step 12 evaluation_report 2026-11-27 --by "Responsable achats" --confirm
```

Dans Docker, `data/rassed` est monté en lecture seule ; l'image ne contient que le catalogue de règles.

## API

| Méthode | Route | Rôle |
| --- | --- | --- |
| GET | `/health` | État global et état de chaque module |
| GET | `/health/<module>` | Santé d'un module (`ok`, `degraded`, `down` ou `stub`) et son schéma |
| GET | `/tenders?status=` | Lots d'AO |
| GET | `/tenders/{n}/risk` | Risque d'expiration des offres (Monte Carlo, « simulé ») et chemin critique |
| POST | `/or/schedule` | Proposition d'affectation aux séances de commission et de CA (CP-SAT) |
| POST | `/or/what-if` | Mêmes données, paramètres modifiés : risques avant / après, AO sauvés |
| GET | `/rules/penalty` | Pénalité de retard : formule, plafond 5 %, source |
| GET | `/alerts?level=&n=&as_of=` | Alertes actives, les plus graves d'abord (information seulement) |
| GET | `/tenders/{n}/alerts` | Alertes d'un AO |
| POST | `/lots/{lot_id}/events` | Enregistrer une étape réalisée (`confirmed: true` obligatoire, BF18) |
| GET | `/lots/{lot_id}/events` | Historique des étapes enregistrées d'un lot |
| GET | `/tenders/{n}/save?threshold=0.5` | Ce qui sauverait chaque lot : plus petit ensemble d'actions sous le seuil (propositions) |
| GET | `/or/save?threshold=0.5` | Idem pour tous les lots ouverts au-dessus du seuil |
| GET | `/or/backtest?as_of=&n=&truth_date=` | Rejeu à une date passée : risque prédit, issue réelle, score de Brier |

```bash
curl "localhost:8000/rules/penalty?amount_excl_vat=100000&daily_rate=1/600&days_late=31"
curl -X POST localhost:8000/or/what-if -H "content-type: application/json" \
  -d '{"changes": {"evaluation_max_days": 30, "extra_board_sessions": [{"date": "2026-12-11", "capacity": 10}]}}'
```

## Tests et frontières

```bash
pytest platform                        # tests unitaires + règles d'import + forme des modules
cd platform && lint-imports            # détail des règles d'import
```

Sans les données AFI, les tests marqués `afi_data` sont ignorés ; les tests `integration` demandent
PostgreSQL (`docker compose up -d postgres`). La CI GitHub lance `lint-imports` puis `pytest`.

## Règles des modules

Chaque dossier de `platform/modules/` contient :

| Fichier | Rôle |
| --- | --- |
| `__init__.py` | paquet |
| `contract.py` | fonctions typées + modèles Pydantic : **seul fichier importable par les autres modules** ; expose `SCHEMA` et `health()` |
| `service.py` | implémentation |
| `adapters/` | si besoin : HTTP (`http.py`), base (`sql.py`), fichiers, Excel, YAML, solveurs externes |
| `tests/` | tests du module |

- Un schéma PostgreSQL par module (`proc_contracts`, `proc_rules`, …), sans jointure entre schémas.
- Les modules ne se parlent que par `contract.py` ; `kernel` n'importe aucun module ; aucun module
  n'importe `app`. Ces règles sont vérifiées par import-linter (`platform/pyproject.toml`).
- Les routeurs HTTP vivent dans `adapters/http.py` et sont montés par `app/api.py` ; un nouveau
  module s'ajoute aussi à la liste `MODULES` de `app/api.py` (route `/health/<module>`).

**Ajouter un module** : copier la forme d'une ébauche existante (par exemple `modules/audit/`),
déclarer ses fonctions dans `contract.py`, l'ajouter à `MODULES` et au contrat d'indépendance de
`platform/pyproject.toml`.

## État des modules

| Module | État |
| --- | --- |
| `proc_importers`, `proc_rules`, `proc_contracts` (AO, lots), `proc_or` | ✅ opérationnels, testés |
| `proc_contracts` : étapes enregistrées et alertes J120 / art. 72 | ✅ opérationnels, testés |
| `inference`, `language`, `voice`, `retrieval`, `guards`, `identity`, `audit`, `insights`, `proc_legal` | ébauches : contrat typé, `health()` = `stub` |
| `web/`, `mobile/`, `widget/` | espaces réservés |

## Variables d'environnement

| Variable | Rôle | Défaut |
| --- | --- | --- |
| `DATABASE_URL` | PostgreSQL commun (`postgres://` accepté) | `postgresql+psycopg://rassed:rassed_local@localhost:5433/rassed` |
| `REDIS_URL` | Redis (Celery, cache) | `redis://localhost:6379/0` |
| `RASSED_AS_OF` | date de calcul figée (démo reproductible) | aujourd'hui |
| `RASSED_TENDER_SOURCE` | `db` ou `json` (lecture directe de `data/rassed/clean`) | `db` |
| `RASSED_DATA_DIR`, `RASSED_RULES_FILE` | emplacements des données Rassed | `data/rassed`, `data/rassed/rules/rules_draft.yaml` |

## Rassed : calculs

- **Règles** (`proc_rules`, catalogue `data/rassed/rules/rules_draft.yaml`) : jalons J60 / J90 /
  J120 − 45 / J120 (ouverture + 121 jours), pénalité `min(montant HT × taux × jours, 5 % × montant final HT)`
  arrondie au millime, seuils de l'article 50 (statut `to_confirm`), objectif interne d'évaluation de
  15 jours (`inactive`). Chaque résultat porte sa formule, sa source et son statut.
- **Alertes** (`proc_contracts`, niveaux calculés par `proc_rules`) : rappel de 5 à 1 jour avant (catalogue), échéance le jour même, retard jusqu'à 5 jours, puis escalade à la DG (seuil de 5 jours = hypothèse à confirmer). J120 parcourt les quatre niveaux ; J60, J120 − 45 et J90 sont des jalons (rappel et échéance seulement) ; l'avis de la commission de contrôle (art. 72, 20 jours, `to_confirm`) aussi. Les alertes informent : aucune notification n'est envoyée sans décision humaine.
- **Étapes** : chaque date d'étape est confirmée par une personne (`recorded_by`, `confirmed`), jamais dans le futur ; une correction exige une note. Le statut et les jalons J sont recalculés et chaque enregistrement est conservé dans `proc_contracts.lifecycle_events` (un nouvel import des Excel AFI remplace les dates des lots, pas cet historique).
- **Recherche opérationnelle** (`proc_or`) : durées observées en 2026 ; risque d'expiration par
  Monte Carlo (10 000 tirages, graine fixe, étiqueté « simulé ») ; chemin critique et marge par
  rapport à J120 ; ordonnanceur CP-SAT (d'abord minimiser les offres expirées, puis l'attente, pondérées
  par le montant) ; « et si » à tirages aléatoires communs. Les hypothèses (délai de signature,
  calendriers et capacités des séances) sont des paramètres listés dans chaque résultat, à confirmer
  avec l'AFI.
- **Affichage du risque** : 10 000 tirages ne prouvent ni 0 % ni 100 % ; un risque simulé s'affiche
  « < 1 % (simulé) » sous 1 %, « > 99 % (simulé) » au-dessus de 99 %, sinon en pourcentage entier.
  Seul un fait (offres déjà expirées) s'affiche « 100 % (constaté) ». Champ `risk_display` dans l'API.
- **« Qu'est-ce qui sauverait cet AO ? »** : quatre leviers, du moins au plus coûteux : signer dans les
  K jours suivant le CA, obtenir le rapport d'évaluation avant une date, tenir une séance de commission,
  tenir une séance du CA (préavis minimal de 3 jours, hypothèse). La recherche essaie les combinaisons
  par effort croissant et s'arrête au premier niveau qui fait passer le risque sous le seuil, avec les
  dates les plus tardives possibles. Une option n'est retenue que si son risque, confirmé sur 10 000
  tirages, est sous le seuil d'au moins deux erreurs-types ; une variante « sûre » (< 5 %) est
  ajoutée quand elle existe. Si rien ne suffit, ou si J120 est déjà passé, Rassed propose de vérifier
  avec le juriste la prolongation de validité des offres ou une relance (recommandations à confirmer).
- **Rejeu (backtest)** : refait le calcul à une date passée en ne gardant que ce qui était connu ce
  jour-là (dates, avis, attributaire et montant masqués ; durées observées jusqu'à cette date), puis
  compare à l'issue réelle (score de Brier, alertés / manqués au seuil de 50 %). Rejeu des AO 1 à 5 au
  15 juillet 2026 : avec le calendrier de CA par défaut (tous les 28 jours, aucune séance n'ayant encore
  eu lieu), le modèle annonce moins de 1 % pour les 9 lots qui ont ensuite expiré ; avec la vraie date
  du CA (24 septembre), il les signale tous. Le calendrier réel des séances est donc la donnée décisive
  à obtenir de l'AFI.

## Conventions

- Code et identifiants en anglais ; textes pour les utilisateurs en français et en arabe (RTL) ;
  documentation en français.
- Chaque règle et chaque calcul a un test, limites comprises (dont le plafond de 5 %).
- Une branche par grande fonctionnalité (`feat/...`), petits commits, fusion par pull request.
