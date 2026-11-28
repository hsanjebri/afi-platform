# proc_rules : catalogue de règles et confirmation des règles légales

Le catalogue (`data/rassed/rules/rules_draft.yaml`) porte les délais, seuils et pénalités. Les chiffres viennent du
code et du catalogue, jamais d'un modèle. Aucun modèle n'intervient dans la confirmation.

## Statut effectif

Le statut écrit dans le YAML est une déclaration ; le statut **effectif** est ce que le code lit.

- Règle contractuelle ou interne : le statut effectif est celui du catalogue.
- Règle `legal` : elle n'est `active` que si une confirmation enregistrée correspond à son empreinte actuelle et à
  son article, et si cet article existe dans le corpus (`proc_legal`) dans une version non fictive d'un texte
  juridique (loi, décret ou arrêté). Au moindre doute ou à la moindre erreur de lecture, elle est `to_confirm`.
- Chaque résultat légal porte l'article et la version lus ; une règle non active ne porte aucune version.

## Rendre une règle légale active

1. Charger le texte consolidé dans le corpus : `rassed import-legal <fichier.yaml>`.
2. Lire l'article cité par la règle dans cette version (`rassed rules-status --rule ID` montre ce qui manque).
3. Confirmer : `rassed confirm-rule ID --text-id T --version V --by "Prénom Nom" --attest`.
   Sans `--attest` la commande refuse (`attestation_missing`). Les valeurs `to_confirm` du catalogue doivent d'abord
   être renseignées par un commit relu : la commande atteste les valeurs, elle ne les écrit pas.

`--by` est le nom saisi par l'opérateur : Rassed ne peut pas le vérifier, il est enregistré tel quel. Les identités
de machine (`system`, `agent`, `claude`…) sont refusées. Il n'existe aucune route HTTP ni outil d'agent pour confirmer.

## Pourquoi rien n'est actif dans le catalogue livré

Personne ne détient aujourd'hui le décret consolidé : aucune règle légale n'a été confirmée et le catalogue livré n'en
marque aucune `active`. Tant qu'une personne n'a pas confirmé, `rassed rules-status` les montre `to_confirm` avec la
raison (`aucune confirmation enregistrée`, `valeurs du catalogue encore à confirmer`, …).

## Empreinte : ce qui annule une confirmation

La confirmation porte l'empreinte des valeurs de la règle. Tout changement d'une valeur de la règle dans le
catalogue (durée, type de jours, lecture, article cité…) annule la confirmation : la règle repasse `to_confirm`
(`confirmation_outdated`) jusqu'à une nouvelle confirmation. Le catalogue est relu quand le fichier change.
Une confirmation est visible au plus 30 secondes plus tard dans un autre processus (cache) ; elle l'est tout de suite
dans le processus qui l'a enregistrée.

## Période ou plafond

Le champ `reading` d'une règle légale vaut `period` (le texte fixe une durée à compter) ou `ceiling` (le texte
fixe un plafond, pas une échéance). Seules ces deux valeurs, ou `to_confirm`, sont valides ; `null` ou une faute de
frappe est un problème de catalogue. Une règle confirmée en `ceiling` ne produit aucune date légale ni la
formulation « période » : elle donne la valeur `None` et le signal `legal_ceiling_no_date`.

## Audit

La ligne de confirmation est écrite d'abord ; l'entrée d'audit en est dérivée (même personne, même heure). Si
l'écriture d'audit échoue, la confirmation reste enregistrée et la commande le dit : `rassed rules-audit-repair`
ré-écrit les entrées manquantes (elle affiche leur nombre).

## Article 50 et orientation de la commission

- Article 50 : une valeur exactement sur une borne ne reçoit aucune procédure tant que le caractère inclusif de
  la borne n'est pas confirmé ; une valeur en dehors des bornes suit `procedure_below_min` / `procedure_above_max`
  seulement une fois ceux-ci confirmés.
- Orientation vers un comité (`committee_routing`) : la réponse est `undetermined`, avec une raison, tant que les
  seuils ne sont pas saisis et confirmés ; le catalogue livré n'en contient aucun.

## Commandes

- `rassed rules-status [--rule ID] [--missing-only]` : une ligne par règle (statut du catalogue, statut effectif,
  ce qui manque), puis les problèmes du catalogue. Lecture seule, n'affiche aucun texte légal.
- `rassed confirm-rule ID --text-id T --version V --by "…" --attest` : voir plus haut.
- `rassed rules-audit-repair` : complète l'audit des confirmations enregistrées.
