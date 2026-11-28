# Dalila : API de lecture des zones et des lots, pour la carte

- **Issue :** #198 (« Dalila: read API for zones and lots, for the map »)
- **Status :** prêt à construire
- **Nature / produit :** features · dalila
- **Modules touchés :** `platform/modules/dalila_tools` (modèles, `map_views.py`, contrat, adaptateur HTTP,
  tests et README), `platform/app/api.py` (un routeur), `platform/app/access.py` (une constante et quatre
  lignes de matrice), `platform/app/tests/test_access.py` (quatre entrées et le compte épinglé),
  `platform/app/tests/test_api_dalila_map.py` (nouveau).
- **Base :** `main` @ `49cfd8c` (2026-11-28) ; branche
  `issue-198-dalila-read-api-for-zones-and-lots-for-t`
- **Date :** 2026-11-28

## Contexte

`dalila_data` (#25) et `dalila_tools` (#26) sont fusionnés mais n'exposent **aucune route HTTP**. Le site
Dalila (#32) n'a donc rien à dessiner pour sa carte. L'issue demande quatre lectures minces au-dessus des
contrats existants : la liste des zones visibles avec leur centre, une zone (contour, fiche, services,
équipements, indicateurs), les lots d'une zone avec leur empreinte et leur statut, et un lot (fiche et
proximité).

Rien n'est calculé ici : chaque chiffre vient de `dalila_data` et de la fiche de zone (`ZoneSheet`), chaque
géométrie et chaque fait cite sa ligne, et aucun code AFI n'est interprété. Aucun modèle de langage
n'intervient, aucune donnée personnelle ne sort, rien n'est écrit ni envoyé : quatre `GET`.

## Décisions

| # | Décision | Pourquoi | Alternative écartée |
|---|---|---|---|
| D1 | Les routes et les nouvelles lectures vivent dans **`dalila_tools`** (`adapters/http.py` + 4 fonctions de contrat), pas dans `dalila_data`. | `dalila_tools` applique seul T6 (zones visibles et connues : `proximity.subject_zone` / `subject_lot`), la version des données (`provenance.read_consistently`) et les citations `RowRef`. Les lectures brutes de `dalila_data` serviraient la zone masquée 2. | Routeur sur `dalila_data` avec `visible_only=True` et une vérification `.visible` à la main : duplique T6, sans citation ni version des données. |
| D2 | `zone_hidden` → **404** `{"reason": "zone_hidden"}` (même statut qu'« inconnu », la raison reste telle quelle). | Les lecteurs sont des rôles internes ; le mot de raison est un vocabulaire fermé (`SubjectNotFound.REASONS`), jamais une donnée. | 403 : mélangerait « rôle refusé » et « sujet non servi » dans les tests de matrice. |
| D3 | `DataNotImported` et `DataChanged` → **503** `{"reason": "data_not_imported"}` / `{"reason": "data_changed"}`. | La base de CI/dév est migrée mais non importée : un rôle autorisé ne doit pas recevoir un 500. | Charger les données synthétiques globalement dans les tests : masque le défaut. |
| D4 | Accès : constante `DALILA_MAP_READERS = frozenset({"dalila_admin", "afi_agent"})` pour les 4 routes `GET`. **Pas PUBLIC.** | Toutes les tables exposées sont de niveau `internal` ; `ZoneSheet` porte `unit_price`, `private_price`, `price_rate`. | PUBLIC « parce que c'est une carte » : servirait des données internes sans session. |
| D5 | Les empreintes ne sont **pas jointes de force** aux lots : chaque lot porte `footprints: list[MapShape]` (0..n, appariées sur `lot_id`), et les empreintes à `lot_id=None` vont dans `unmatched_footprints` de `ZoneLots`. | Données réelles : empreintes orphelines (zone 1 `'5'`, zone 3 `'Z9'`), lots sans empreinte (11, 12). Une jointure 1-1 perdrait ou inventerait. | Une seule `geometry` par lot : perd silencieusement les orphelines et les lots à plusieurs empreintes. |
| D6 | « Statut » d'un lot = **statut de géométrie** (`footprint_status`) plus l'entier brut `state_code`, **non interprété** (`code_meanings="undocumented"` comme ailleurs dans `dalila_tools`). | La signification de `state_code` n'est pas documentée par l'AFI (`dalila_data/contract.py:4`). | Étiqueter « libre / vendu » : fait inventé. |
| D7 | Centre d'une zone = le `Zone.location` **stocké par l'AFI**, seulement quand `location_status == "ok"` ; sinon `centre=None` et le statut. Aucun centroïde calculé depuis le contour. | Les faits viennent du code **et de la donnée** ; un centre calculé est un fait nouveau absent du dossier AFI. | Centroïde du contour : inventé, et des contours sont `unparsable`. |
| D8 | `GET /dalila/lots/{lot_id}` renvoie `lot_sheet` + `lot_proximity` ; la proximité est celle **de la zone du lot** (`scope="zone"`), les distances depuis le lot lui-même étant `sheet.services`. | Le texte de l'issue est trompeur ; le front (#32) doit l'étiqueter « distances de la zone ». | — |
| D9 | Les nouvelles fonctions ne sont **pas** ajoutées à `TOOLS` (outils de l'agent). | Ce sont des lectures de carte ; `test_end_to_end` vérifie `TOOLS == _calls()`. | — |
| D10 | `dalila_tools` n'est **pas** ajouté à `app.api.MODULES` (pas de `/health/dalila_tools`). | Le delta de matrice reste exactement 4 routes ; hors périmètre. | L'ajouter : +1 route PUBLIC, +1 au compte ; peut être une suite. |

## Les quatre routes

Préfixe `/dalila`, balise OpenAPI `dalila_map`, toutes en `GET`, rôles `DALILA_MAP_READERS`.

| Route | Réponse | Contenu |
|---|---|---|
| `GET /dalila/zones` | `ZoneMarkers` | `zones: list[ZoneMarker]` (zones visibles, triées par code) + `data_version` |
| `GET /dalila/zones/{zone_code}` | `ZoneMap` | `outline: MapShape \| None`, `sheet: ZoneSheet`, `data_version` |
| `GET /dalila/zones/{zone_code}/lots` | `ZoneLots` | `zone_code`, `lots: list[LotOnMap]`, `unmatched_footprints: list[MapShape]`, `data_version` |
| `GET /dalila/lots/{lot_id}` | `LotDetail` | `sheet: LotSheet`, `proximity: ProximityResult`, `data_version` |

Modèles (`dalila_tools/models.py`, tous `_Model` : figés, `extra="forbid"`, aucun chiffre dans un nom de
champ) :

- `MapShape` : `status: GeometryStatus`, `geometry: dict | None` (GeoJSON, seulement si `status == "ok"`),
  `sources: list[RowRef]` (`zone_outlines`/`zone_code` ou `lot_footprints`/`lot_number`).
- `ZoneMarker` : `code`, `name_fr`, `name_ar`, `centre: GeoPoint | None`, `centre_status: GeometryStatus`,
  `has_outline: bool`, `sources` (`zones`/`code`).
- `ZoneMarkers` : `zones`, `data_version`.
- `ZoneMap` : `outline`, `sheet`, `data_version`.
- `LotOnMap` : `lot_id`, `lot_number`, `state_code` (brut), `code_meanings = "undocumented"`,
  `footprint_status`, `footprints`, `sources` (`lots`/`lot_id`).
- `ZoneLots` : `zone_code`, `lots`, `unmatched_footprints`, `data_version`.
- `LotDetail` : `sheet`, `proximity`, `data_version`.

Aucun modèle de `dalila_data` n'est imbriqué (`ZoneOutline`, `Footprint` ne sont pas `extra="forbid"` et
casseraient `test_models_are_frozen_and_refuse_unknown_fields`) : `map_views.py` les convertit en `MapShape`.

## Mise en œuvre (`platform/modules/dalila_tools/map_views.py`)

- Chaque fonction lit dans `provenance.read_consistently(...)` : `DataNotImported` et `DataChanged` remontent
  tels quels, même quand `list_zones` renvoie `[]` (la version est lue avant la lecture).
- `zone_markers` : `service.reads().list_zones(visible_only=True)`, tri par code ; centre seulement si
  `location_status == "ok"` et `location is not None`.
- `zone_map` / `zone_lots` : `proximity.subject_zone(code)` d'abord (T6), puis `reads.zone_outline`,
  `reads.list_lots(code)`, `reads.lot_footprints(code)`. La fiche de zone réutilise
  `sheets._build_zone(zone, config)` **dans la même** fermeture, donc une seule version.
- `lot_detail` : `sheets.lot_sheet` + `proximity.lot_proximity` ; si les deux `data_version.run_id`
  diffèrent, on réessaie une fois puis on lève `DataChanged` (même contrat que `read_consistently`).
- Jamais de `get_zone` sans la vérification de visibilité ; jamais de lecture de `lot_holders` ni des tables
  `chatbot_*` (aucune méthode de lecture correspondante sur `DalilaSource`, et on n'en ajoute pas).

## Cas limites couverts

- Zone masquée 2 : 404 `zone_hidden` sur `/zones/2` et `/zones/2/lots` ; jamais dans `/zones`.
- Lots 3 (`2B`), 5 (`7`), 6 (`007`) : `zone_withheld`/`zone_unknown` selon la résolution ; lot 4 (`99`) :
  `zone_unknown` ; lot inconnu 999 : `not_found`.
- Zones 3 et 4 : `centre=None` avec `centre_status` `missing` / `unparsable`.
- Empreintes orphelines (`'5'` en zone 1, `'Z9'` en zone 3) : `unmatched_footprints`, jamais rattachées.
- Lots 11 et 12 : `footprints == []` ; lot inconnu : 404.
- Base migrée sans import : 503 `data_not_imported` sur les 4 routes, pour un rôle autorisé.
- Identifiants non entiers (`/dalila/lots/abc`, `/dalila/zones/x`) : 422.

## Tests

- `platform/modules/dalila_tools/tests/map_helpers.py` : un `FakeReads` (zones dont une masquée, lot de zone
  inconnue, lot retenu, empreinte orpheline, lot à 2 empreintes, lot sans empreinte, `last_import()` réglable)
  et un contexte `fake_reads()`.
- `platform/modules/dalila_tools/tests/test_map.py` : zones visibles seulement ; centre selon les 4 statuts
  (paramétré) et point manquant ; refus zone masquée/inconnue pour les deux routes de zone ; jointure des
  empreintes 0/1/2 + orpheline (comptes numériques) ; `state_code` brut ; contour absent ou non `ok` ;
  refus de `lot_detail` (4 raisons, paramétré) ; `proximity.scope == "zone"` ; `DataNotImported` sur les 4
  lectures ; `lot_detail` réessaie une fois quand les `run_id` de la fiche et de la proximité diffèrent puis
  lève `DataChanged` (faux à `run_ids` réglables, comptes d'appels numériques) ; toutes les citations dans
  `EXPOSED_TABLES`.
- `test_end_to_end.py` : lecture de carte sur les données synthétiques (codes `[1,3,4,5,7,8]`, zones 3/4 sans
  centre, orphelines, lots 11/12 sans empreinte, zone 3 sans lot).
- `platform/app/tests/test_api_dalila_map.py` : les 4 routes sur les données synthétiques en base temporaire ;
  404 inconnu/masqué, raisons de refus des lots, 422, 503 sans import, 503 `data_changed` sur les 4 routes
  (paramétré), 403 hors lecteurs, 401 sans session ;
  aucun champ ni valeur personnelle dans les corps ; le contrôle de fuite mord sur un faux corps.
- `platform/modules/dalila_tools/tests/test_real_map.py` (marqueur `dalila_dump`) : zones visibles seulement,
  chaque zone visible répond, la jointure des empreintes rend compte de toutes les empreintes, centre
  seulement si `ok`.
- `platform/app/tests/test_access.py` : 4 entrées dans `LITERAL_MATRIX`, `DALILA_MAP_ROUTES` ajouté au
  contrôle de couverture, `SAMPLE_PARAMS["zone_code"]`, compte épinglé +4.

## QA

- API locale sur les données synthétiques (`load_synthetic` en base de dev), connecté comme `afi_agent` :
  parcourir les 4 routes pour les zones 1, 2, 3, 999 et les lots 1, 3, 4, 999 ; vérifier statuts et `reason`.
- Le même parcours comme `procurement_officer` → 403 ; déconnecté → 401.
- Base migrée vide → 503 `data_not_imported` sur les 4.
- Dump AFI local : `GET /dalila/zones` compte les zones visibles ; vérifier qu'aucun centre n'est calculé.
- `/docs` : les 4 routes apparaissent avec leurs schémas typés (ce que #32 codera).

## Ce qui pourrait casser en silence

1. Fuite de zone masquée si une fonction lit `get_zone`/`zone_outline`/`lot_footprints` avant `subject_zone` :
   couvert par les tests zone 2 et lots 3/4/5/6, pas par les tests 999.
2. 500 au lieu de 503 si `DataNotImported` n'est pas traduit : le test de matrice appelle la base configurée
   (migrée, non importée).
3. `KeyError` dans `SAMPLE_PARAMS` si le paramètre de chemin est renommé (`zone_code`).
4. Compte épinglé de `test_access.py` : rebaser et recompter, sans changer le nombre à l'aveugle.
5. Test de fuite qui ne peut pas échouer : ne pas chercher `"SYNTH-SENTINEL"` nu (les noms de zones le
   portent) ; garder `test_leak_check_bites`.
6. Contrôles automatiques de `test_models` : imbriquer un modèle `dalila_data` ou un champ avec un chiffre
   casse loin du changement.
7. Ordre des routes : `/dalila/lots/{lot_id}` et le préfixe Rassed `/lots/{lot_id}/events` sont distincts ;
   une future route statique `/dalila/zones/search` serait capturée par `/dalila/zones/{zone_code}` (422) —
   la placer au-dessus.
8. Étiquetage du front : la proximité d'un lot est celle de sa **zone** (D8) ; le README le dit.
9. Skips en CI : `test_api_dalila_map.py` n'utilise que `skipif(not db_available())` ; avec
   `AFI_TESTS_FORBID_SKIPS=1` il doit vraiment tourner (Postgres est là).
