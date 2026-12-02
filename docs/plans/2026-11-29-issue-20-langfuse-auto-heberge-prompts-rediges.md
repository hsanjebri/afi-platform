# Plan #20 — Langfuse auto-hébergé, prompts rédigés uniquement

Issue : https://github.com/hsanjebri/afi-platform/issues/20 (ops, platform, wave-3 ; plan S2-02, S2-08).
Bloquée par #5 (inference) et #17 (Compose) : toutes deux en place.

## Objectif
Chaque appel modèle enregistré par le meter apparaît dans Langfuse ; aucune valeur confidentielle n'y apparaît.
Faits par le code, mots par le LLM : l'exportateur ne calcule rien de métier.

## Décisions
- **D1** `calls` ne reçoit jamais de texte. Le texte rédigé est capturé au moment de l'appel (là où le wire
  rédigé existe), passe par la file du meter dans `MeterRow.trace_text` (non persisté dans `calls`) et
  `SqlSink` l'écrit dans `inference.trace_payloads`, même transaction. Si la barrière refuse, seul
  `text_status` est gardé.
- **D2 barrière texte** : texte exporté seulement si niveau ≤ internal, destination non locale, requête
  sans aucune personne ni valeur connue, et rédaction de chaque chaîne de `protection.scan_set` (seule,
  jointe avec espace, jointe sans séparateur) sans trouvaille. La réponse passe la même barrière
  (`output_withheld`). Lignes `blocked` / `cached` / `no_model` : métadonnées seules (`not_applicable`).
- **D3 livraison** : anti-join `calls` ⟕ `trace_deliveries(call_id, delivered_at)`, lot borné
  (`batch_size`), fenêtre `lookback_hours`, ids enregistrés seulement après 2xx. Un id inférieur commité
  après un id supérieur déjà livré est quand même livré. Payload supprimé à la livraison + purge TTL.
- **D4 lignes perdues** : le compteur du meter est par processus ; l'export envoie `dropped` / `lost` du
  processus exportateur avec son nom. Limite documentée : le worker ne voit pas les pertes de l'api.
- **D5 trace_id** : si `trace_id` n'est pas un id OTel de 32 hex, il part dans `metadata.afi_trace_id`.
- **D6 Compose** : tout reste dans `docker-compose.yml` sous `profiles: [langfuse]`. Le `down -v` applicatif du
  README reste ; est refusé tout `down -v` qui nomme le profil ou les volumes Langfuse.

## Unités (ordre strict)
1. Réglages, migration `inference_0003`, barrière `trace_gate.decide_text`.
2. Capture au moment de l'appel (`meter.py`, `service.py`, `protection.py`).
3. Exportateur `trace_export.export_traces` (client HTTP restreint à l'hôte Langfuse configuré).
4. Planification worker (beat seulement si `LANGFUSE_ENABLED`).
5. Compose : profil `langfuse`, images épinglées par digest, ports sur 127.0.0.1, aucun secret littéral.
6. Documentation et preuve.

## Interdit par les règles d'or
Aucun texte brut, montant, estimation, offre, nom de soumissionnaire ni donnée personnelle vers Langfuse ;
aucune clé dans le dépôt ; Langfuse ne bloque ni ne fait échouer jamais un appel modèle ; rien de BF18 touché.

## Vérification
`cd platform && python -m pytest -x -q` avec `AFI_TESTS_FORBID_SKIPS=1`, `lint-imports`.
