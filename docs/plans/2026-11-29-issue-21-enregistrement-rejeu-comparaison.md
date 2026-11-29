# Plan — #21 Enregistrement des appels, rejeu sur un autre modèle, comparaison qualité/coût

Statut : prêt pour implémentation. Module propriétaire : `modules.inference` (aucun nouveau module).

## Objectif

Chaque appel réussi et non servi par le cache (`generate`, `decide`, `stream`) est enregistré, rédigé,
dans la base d'AFI. Un rejeu passe les enregistrements sur un registre candidat par la porte ordinaire,
puis le code — jamais un modèle — compare l'accord des décisions, la similarité des mots, les nombres
conservés, le coût, les jetons et la latence. Un rapport sans texte précède tout changement de
registre.

## Décisions de conception (à ne pas rouvrir)

1. **Point de capture = pré-restauration.** Le recorder reçoit la réponse brute de l'adaptateur, avant
   `protection.restore`, et les sources brutes (`request_sources`). Il se rédige lui-même avant
   stockage : les vrais noms ne reviennent jamais.
2. **`stream` a son propre point de capture.** Il ne passe pas par `_serve`. Le flux accumule les
   morceaux texte et remet la capture à `done=True` ou à `close()` (fermeture anticipée : appel partiel).
3. **Pas de capture sur un hit de cache** : le retour cache sort avant la chaîne.
4. **Stockage dans AFI uniquement**, table neuve `inference.recordings` (révision `inference_0003`).
   Aucune colonne ajoutée à `inference.calls`.
5. **Le recorder échoue fermé.** Tout refus, toute valeur connue trop courte, tout constat personnel,
   toute exception : la capture est jetée, la raison comptée, aucune exception ne remonte à l'appel.
6. **Niveau stocké monotone** : `ON CONFLICT (trace_id) DO UPDATE SET level` ne fait que monter.
7. **Rejeu par la porte ordinaire** : `contract.generate/decide/stream` sous un runtime dont le
   `registry_file` est le registre candidat, sans cache ni enregistrement, avec un mètre synchrone qui
   ne jette aucune ligne. Jamais d'appel direct à un adaptateur.
8. **Rapport sans texte** : nombres, digests et codes seulement. Aucune réponse, aucune option, aucun
   prompt.
9. **Purge quotidienne indépendante du réglage** : la tâche Celery s'exécute même quand
   l'enregistrement est désactivé ; elle utilise le store, pas la capture.
10. **La porte CI compare le digest du registre de la révision de base.** Un rapport est produit
    avant la modification du registre.

## Contrat public ajouté (`contract.py`)

- `Recording` (`_PrivateModel`, texte masqué du repr et des erreurs), `RecordingStats`,
  `ReplayOutcome`, `Comparison`, `ReplayReport`.
- `recordings`, `purge_recordings`, `recording_stats`, `replay`, `save_report`, `reports`,
  `last_report_for`.

## Unités

| Unité | Contenu |
|---|---|
| U1 | Migration `inference_0003`, table `inference.recordings`, `SqlRecordingStore`, `MemoryRecordingStore`, lecture et purge |
| U4a | Schéma du rapport, chaîne de séquences, digests sha256 du registre |
| U4b | Comparaison calculée : accord, similarité, nombres distincts, coût, jetons, latence, dépense inconnue |
| U2a | `guards.value_matchable`, recorder fail-closed (thread dédié, file bornée, raisons comptées) |
| U2b | Câblage dans `service`, `runtime`, `config` ; capture `generate`, `decide`, `stream` |
| U3 | Rejeu par la porte, mètre sans perte, preuve d'absence de réseau sur un refus |
| U5 | Purge quotidienne (rétention 30 jours) indépendante du réglage |
| U6a | Porte CI : registre modifié sans rapport sur le digest de base |
| U6b | CLI `python -m app.replay` et rapport de référence |

## Règles et seuils testés

- Rétention : 29 j 23 h 59 min conservé, exactement 30 j supprimé.
- Niveau : `internal` → `confidential` monte ; `confidential` → `internal` ne redescend pas.
- Valeur connue d'un caractère non appariables, deux caractères appariables.
- Similarité : textes identiques = 1, disjoints = 0, vides des deux côtés = 1, un seul vide = 0.
- Nombres : jetons numériques distincts ; 120 conservé ne vaut pas 121.
- Coût nul = coût inconnu, jamais « vert ».
- Échec après envoi = dépense inconnue ; `not_configured` (pré-envoi) ne l'est pas.
- Chaîne de rapports : séquence 1..N sans trou ni doublon ; le dernier rapport porte le digest du
  registre de base.

## Interdits

Aucun LLM dans l'enregistrement, le rejeu, la comparaison ou le rapport. Aucun texte dans les
rapports, la CI ou les logs. Aucune donnée confidentielle vers un modèle externe : le rejeu passe par
`gate` et `EXTERNAL_MAX_CLEARANCE`. Aucune clé ni secret. Aucune décision automatique : rejouer et
comparer ne modifie pas `registry.yaml`.
