# Plan — issue #27 : fiabilité des règles d'activité Dalila

- **Issue :** #27 (`Part of #27` : la porte d'acceptation sur les vrais cahiers des charges reste ouverte)
- **État :** implémenté (U1 `dalila_activities`, U2 `app`) ; vérification humaine à faire
- **Modules touchés :** `platform/modules/dalila_activities` (U1), `platform/app/tests` (U2)
- **Base :** `63c7567`, branche locale issue de `origin/main` ; la PR #163 est déjà fusionnée, #25 et #5 sont closes
- **Plan item :** D1-03 · phase 1 · vague 2
- **Date :** 2026-11-29

## Périmètre

Réutiliser le module `dalila_activities` livré par #163. La vérification d'activité et celle du voisinage lisent
uniquement les lignes du snapshot confirmé, avec citation `contractual` du document, de sa version, de la page et de
la phrase exacte. Le dossier et la page sont des données, jamais des instructions. Ni les textes ni les citations ne
figurent dans une erreur ou un journal.

La confirmation exige une personne, une tentative et son entrée d'audit ; l'ordre des refus et le compare-and-set sont
conservés. Les modifications de lignes après confirmation n'altèrent pas le snapshot : elles sont visibles par
`edited_since_confirmation` (27-30).

Le vocabulaire est une graine `to_confirm`, remplaçable par configuration. Son empreinte est calculée sur le YAML
canonique : un changement de contenu pertinent rend la confirmation inutilisable ; un changement de mise en forme ou
de commentaire ne la rend pas périmé.

Hors périmètre : nouveau moteur OCR, propositions par modèle, indices arabes, source réelle de l'activité des
voisins, ontologie #28, conversation #30, OCR Rassed #55. La source de voisinage livrée reste indisponible. Pas de
nouvel écran.

## Défaut corrigé

`service.py` gardait `_vocabulary` pour toute la vie du processus. `checks.staleness` comparait bien les empreintes,
mais recevait un objet périmé : déplacer un terme d'une activité interdite vers une activité autorisée changeait le
fichier et laissait la réponse `forbidden`. Après ce changement, la lecture suivante voit le nouveau fichier et les
deux contrôles comme le tableau répondent `not_confirmed`, `reason=confirmation_stale`,
`stale_because=vocabulary_changed`, sans citation ni résultat de voisinage, jusqu'à une nouvelle confirmation humaine.

Question distincte, non résolue ici : un retour de vocabulaire A → B → A peut rendre une confirmation sur A de nouveau
utilisable, puisque la comparaison porte sur l'empreinte courante. Une invalidation historique stricte demanderait un
suivi persistant partagé des révisions, son initialisation pour les confirmations existantes et les courses entre
processus ; elle n'est pas prétendue fournie par un simple rechargement.

Le seuil `min_page_chars=20` du plan initial reste inchangé : une page de 19 caractères non blancs part à l'OCR et
reste non lue sans moteur ; une page de 20 reste en texte. Ce plan ne qualifie pas cette perte de corrigée.

## Ordre d'atterrissage

**U1 `dalila_activities` → U2 `app`** : U2 dépend du comportement public livré par U1, les deux ne sont pas dans la
même vague.

### U1 — frontière du module

- `service.py` : retirer le cache global `_vocabulary`. Chaque opération publique qui en a besoin relit le fichier
  configuré et construit un seul objet cohérent pour sa lecture, son appariement et sa comparaison. Ni `mtime`, ni
  taille, ni chemin ne servent de clé. `get_settings()` reste caché : changer le chemin de configuration dans
  l'environnement d'un processus déjà lancé n'est pas promis ; remplacer le contenu du fichier configuré est pris en
  charge. `health()` relit donc aussi le vocabulaire et signale un échec.
- `vocabulary.py` : lire au plus `MAX_FILE_BYTES + 1` octets depuis un seul descripteur et refuser au-delà de la
  limite, même si `stat` annonce moins. À la limite exacte, un YAML valide est accepté. Fichier absent, illisible,
  invalide ou trop gros : erreur existante, sans texte de fichier et sans retour à l'ancien objet.
- `review.py` : `current_fingerprint_for(vocab, current_vocabulary=None)` et
  `confirm_zone(..., current_vocabulary=None)` ; `None` conserve les appels de test avec un vocabulaire injecté, le
  service de production passe son fournisseur. Le callback d'empreinte, utilisé **dans** `begin_confirmation` et
  `activate_confirmation`, relit le vocabulaire et l'intègre à `table_fingerprint` :
  - changement après la lecture du tableau et avant `begin` → `table_changed` ;
  - changement après l'audit et avant l'activation → le chemin existant décide `abandoned`, écrit l'audit
    d'abandon et renvoie `ReviewRefused("superseded")` ;
  - échec de chargement dans le callback → empreinte sentinelle impossible pour un SHA-256 valide, même refus fermé,
    sans capturer le contenu de l'erreur.
  L'ordre `not_pending` → empreinte modifiée → `already_confirmed` → activation, l'identité de l'acteur et les
  invariants d'audit ne changent pas.
- `README.md` : rechargement, échec fermé, limite A → B → A, seuil de page courte, procédure réelle.

Contrat public inchangé : `contract.py` et ses modèles ne bougent pas.

#### Tests U1

- `test_public_checks_and_table_stale_when_vocabulary_file_changes` : un processus, fichier temporaire réellement
  configuré, deux activités confirmées de statuts opposés ; déplacement d'un terme ; empreinte changée ; les trois
  surfaces périmées sans citation ni constat ; confirmation explicite de B puis réponse citée ; commentaire seul
  ensuite, empreinte sémantique et confirmation inchangées.
- `test_same_size_same_mtime_vocabulary_rewrite_is_detected` et
  `test_atomic_vocabulary_file_replace_is_detected` : aucune dépendance aux métadonnées.
- `test_unreadable_or_invalid_vocabulary_never_serves_cached_rules` : fichier absent, YAML invalide et trop grand
  après confirmation ; aucune ancienne règle, erreur sans contenu, santé dégradée ; fichier valide restauré → état
  périmé attendu.
- `test_vocabulary_read_is_bounded_at_limit` et `test_vocabulary_read_rejects_one_byte_over_limit` : 1 000 000 et
  1 000 001 octets, taille demandée au descripteur contrôlée.
- `test_confirmation_rechecks_vocabulary_before_begin`, `test_confirmation_rechecks_vocabulary_before_activation` et
  `test_invalid_vocabulary_before_activation_abandons_attempt` ; le cas avant activation est aussi couvert avec le
  vrai `SqlStore` dans `test_store_sql.py`.
- Les tests existants de citation exacte, noms ambigus, lecture bornée, restauration, relecture sans écriture,
  courses de confirmation, ordre des refus et contrainte de voisinage non évaluée restent verts.

### U2 — frontière HTTP

Aucun nouveau modèle ni endpoint. `adapters/http.py` délègue déjà au contrat ; il n'est modifié que si un test révèle
une traduction erronée. Tests dans `platform/app/tests/test_dalila_activities_wiring.py` :

- `test_http_vocabulary_change_stales_both_checks_and_zone_until_reconfirmed` : administrateur connecté, vrai contrat
  et vrai fournisseur sur fichier temporaire ; confirmation A, déplacement d'un terme, contrôles et tableau périmés
  sans citation ni constat périmé ; confirmation explicite B, puis réponse et citation B. Aucun redémarrage ni
  remplacement artificiel de `service.vocabulary`.
- `test_http_invalid_vocabulary_fails_closed_without_echoing_content` : fichier invalide après confirmation →
  HTTP 422 `invalid_request`, ni ancienne règle ni texte du fichier.

## Porte d'acceptation (hors code)

Bloquée tant que les 25 fichiers ne sont pas fournis et qu'une personne n'a pas vérifié les zones de démonstration.
Préparer un environnement non productif, une copie autorisée des documents et `DALILA_ACTIVITIES_DOCUMENTS_DIR`.
Lancer `python -m modules.dalila_activities extract --zone N` puis `status --zone N` ; un code de sortie 0 signifie
que l'opération a réussi, pas que toutes les pages ont été lues. Un `dalila_admin` humain compare chaque page et
chaque clause pertinente à la table (activités omises, statuts, conditions, règles de voisinage, page et citation),
corrige ou rejette, puis confirme l'empreinte relue. Consigner hors dépôt qui a vérifié, quand, quelles versions et
pages, les écarts et leur résolution.

Vérifier les contrôles sur les zones de démonstration et leur caractère indéterminé quand une règle exige une
activité de voisin indisponible ; vérifier séparément `no_rule`, qui n'est pas un verdict de compatibilité. Ne fermer
#27 que si les documents attendus ont été traités et les zones vérifiées ; sinon communiquer **Part of #27**, les
comptes et les blocages réels.

## Interdits

- Aucun LLM ne calcule un fait, un seuil ou une réponse ; aucun modèle n'est appelé dans ce changement.
- Aucune donnée personnelle ni confidentielle n'est lue ou envoyée ; le voisinage ne lit ni titulaires ni projets.
- Aucune confirmation, attribution, approbation, signature, notification ou paiement automatique (BF18).
- Les clauses de cahier restent `contractual`, jamais `legal` ; aucune clé ni secret ; `data/rassed/raw/` intact.

## Risques silencieux

- Un cache fondé sur `mtime` ou la taille manquerait une réécriture de même taille ; un rechargement dans le seul
  contrôle d'activité laisserait le voisinage ou le tableau faux.
- Un changement entre l'audit et l'activation pourrait activer une tentative dépassée ; une erreur dans le callback
  ne doit pas laisser l'ancienne règle utilisable.
- Le seuil 19/20 peut masquer une clause courte ; déclarer complète une page image comportant quelques caractères
  masquerait le reste. Une réextraction des mêmes octets reste un no-op.
- Formats refusés, pages non lues, phrases écartées ou `accept_incomplete` peuvent donner une table confirmée mais
  incomplète ; `no_rule` ne prouve pas l'absence de restriction dans un document non lu.

## Vérification

Commandes exactes dans le compte rendu :

```bash
cd platform && AFI_TESTS_FORBID_SKIPS=1 PYTEST_XDIST_AUTO_NUM_WORKERS=2 \
  LD_PRELOAD=/usr/lib/x86_64-linux-gnu/libstdc++.so.6 python -m pytest \
  modules/dalila_activities/tests/test_service_vocabulary.py \
  modules/dalila_activities/tests/test_vocabulary.py \
  modules/dalila_activities/tests/test_review.py \
  modules/dalila_activities/tests/test_checks.py \
  modules/dalila_activities/tests/test_ingest.py \
  modules/dalila_activities/tests/test_quotes.py \
  modules/dalila_activities/tests/test_store_sql.py::test_confirmation_rechecks_vocabulary_before_activation \
  -n auto -x -q && lint-imports

cd platform && AFI_TESTS_FORBID_SKIPS=1 PYTEST_XDIST_AUTO_NUM_WORKERS=2 \
  LD_PRELOAD=/usr/lib/x86_64-linux-gnu/libstdc++.so.6 python -m pytest \
  app/tests/test_dalila_activities_wiring.py app/tests/test_dalila_activities_end_to_end.py -n auto -x -q && lint-imports
```
