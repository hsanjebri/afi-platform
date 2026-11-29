# Plan #293 — Dalila Insights : ventilations tout-ou-rien

Module : `platform/modules/insights` (+ textes web). Branche `issue-293-dalila-insights-withhold-whole-breakdown`.

## Problème
Aujourd'hui `projection.visible()` juge chaque cellule seule (>= 5 sessions distinctes). Une cellule masquée peut alors
être retrouvée : total publié (ligne `all`) moins les cellules publiées. Exemple : 5 / 5 / 4 pour un total de 14 : le 4
est masqué, les deux 5 sont publiés, et 14 − 5 − 5 = 4. Le chevauchement (une session dans deux cellules) fausse aussi
toute lecture « somme des cellules ».

## Règle
Un *groupe* = toutes les lignes d'un même (jour, événement, dimension). Le groupe est publié seulement si
1. chaque cellule a `n_sessions >= MIN_SESSIONS` (5, frontière `>=`), ET
2. la cellule résiduelle (sessions sans valeur pour la dimension, `value = '__none__'`) est absente ou à >= 5.
Sinon le groupe entier est retenu (liste vide, déjà permise par le contrat).

- Le chevauchement est sans danger : la règle ne somme ni ne soustrait jamais `n_sessions`, elle teste chaque cellule.
- `n_sessions` reste le maximum par clé (choix de confidentialité inchangé).
- Résiduel à 0 session (événements système sans session) = absent : aucune session à retrouver.
- Le résiduel n'est jamais publié.

## Décision : le total (`all`) reste publié
Avec un groupe tout-ou-rien, total moins cellules publiées ne révèle jamais une cellule masquée (soit toutes sont
publiées, soit aucune). Le total garde sa propre règle >= 5. Question ouverte pour le propriétaire : retenir aussi le
total quand son groupe est retenu ?

## Unités
U0 plan · U1 stockage : ligne résiduelle · U2 `release_whole` (pur) · U3 branchement dans `service.breakdowns`
(demande/offre : jamais de somme partielle de zones) · U4 tests SQL de bout en bout (chevauchement, 5/5/4 pour 14) ·
U5 textes fr/ar « ventilation masquée ».

## Plan QA
- Jour avec zones 5/5/5 : ventilation affichée. 5/5/4 : ventilation vide + note « masquée », total affiché.
- Une session dans deux zones : pas de fuite par soustraction.
- Écran sans ventilation : ni erreur ni zéro. Arabe (RTL) : même note.
- Aucun LLM ne touche seuil ni comptes ; données synthétiques uniquement.
