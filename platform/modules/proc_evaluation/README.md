# proc_evaluation

Tableau comparatif des offres d'un lot, pour la commission d'évaluation. Calculé par le code, en `Decimal`.
**Aucun modèle n'est appelé** : les offres, les montants et les noms des soumissionnaires sont confidentiels.

Données d'exemple : aucune ; les offres viennent du dossier du marché (formulaire d'enregistrement,
`POST /lots/{lot_id}/record/entries`). Les tests utilisent des soumissionnaires fictifs.

## Garanties

1. **Aucun gagnant.** Les offres sont dans l'ordre de réception, jamais par montant. Aucun champ ne désigne un
   rang, un meilleur, un attributaire ou une recommandation. L'attributaire et le montant du lot ne sont jamais
   dans la réponse. Aucune fonction ne lance, publie, attribue, notifie, envoie, signe ou approuve (BF18).
2. **Aucun modèle, aucune sortie.** Le module n'importe ni `inference`, ni `agent`, ni `retrieval`, ni `grounding`,
   ni `proc_assistant`. Il n'écrit rien : ni table, ni audit, ni événement, ni journal de valeurs.
3. **Chiffres issus du code**, en `Decimal`. Pourcentages en pour cent, arrondis à 0,1 (demi vers le haut).
4. **Chaque signalement dit sur quoi il repose** : nature, règle, statut. Article et version seulement si la
   règle est active et les deux sont renseignés. Rien n'est présenté comme légal.
5. **Peu de données, pas de dépistage.** Sous `min_offers` offres, les deux dépistages ne tournent pas
   (`screening_not_run`). Une entrée « simulé » rend le tableau simulé.
6. **Seules les entrées courantes comptent**, contre le lot courant : `bid_after_opening` est recalculé depuis
   l'ouverture actuelle.
7. **Lecture réservée au comité**, étiquetée selon le contenu le plus sensible (voir `guards`).

## Signalements

| Code | Niveau | Condition | Nature / règle |
| --- | --- | --- | --- |
| `abnormally_low_screen` | ligne | au moins `min_offers` offres et montant < `low_ratio` × médiane des autres | recommandation, `evaluation_screening`, à confirmer |
| `far_above_screen` | ligne | au moins `min_offers` offres et montant > `high_ratio` × médiane des autres | recommandation, `evaluation_screening`, à confirmer |
| `identical_amount` | ligne | un autre soumissionnaire a exactement le même montant | recommandation |
| `duplicate_bidder` | ligne | même soumissionnaire (normalisé) sur une autre offre ; prime sur `identical_amount` | recommandation |
| `bid_after_opening` | ligne | reçue après la date d'ouverture actuelle du lot | recommandation |
| `no_offers` / `single_offer` | tableau | 0 ou 1 offre courante | recommandation |
| `screening_not_run` | tableau | 1 < nombre d'offres < `min_offers` | recommandation, `evaluation_screening` |
| `evaluation_over_target` | tableau | la règle `evaluation_target` signale un dépassement | interne, inactive |
| `simulated_entries` | tableau | une entrée « simulé » | recommandation |
