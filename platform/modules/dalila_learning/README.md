# dalila_learning — boucle d'apprentissage de Dalila (#35)

Un mot ou une locution tapée par un visiteur (fr, ar, arabe tunisien en lettres latines, en) devient, la nuit,
un **synonyme d'un concept existant**. Rien d'autre : pas de concept nouveau, pas d'entrée de connaissance, pas
d'écran (le journal d'apprentissage s'affichera dans la console #39).

## Règles d'or appliquées

- **Aucun modèle** n'écrit ni ne choisit un synonyme : comptages, seuils et cohérence sont du code. Le seul appel
  à `guards` est le scan local `scan_outbound` ; aucun texte ne sort d'AFI.
- **Aucune donnée personnelle ni confidentielle stockée** : jeu de caractères strict sur le texte **brut**
  (lettres, espaces, apostrophes, traits d'union, au plus quatre chiffres de suite à l'intérieur d'un mot), scan
  `guards` complet sur le brut **et** sur le terme normalisé, seule la forme normalisée est écrite.
- **Rien de réservé à l'humain** : publier un synonyme n'est ni une attribution, ni une approbation, ni une
  signature, ni une notification, ni un paiement (BF18). Chaque publication, rejet et annulation est audité avec
  sa preuve (`audit`, clé `dalila_learning.<id>`).

## Ce qui est appris

Seuls les boutons `zone:<code>` désignent un concept dans la conversation guidée : le module n'accepte donc que
des synonymes de **zone** (`ZONE_IRI_PREFIX`). Un candidat est un terme tapé (jamais dicté) que la conversation
n'a pas reconnu et que le visiteur a ensuite résolu en choisissant un bouton de zone.

## Contrôles automatiques (règles internes, `recommendation`)

| contrôle | valeur | borne testée |
|---|---|---|
| conversations distinctes | au moins 5 | 4 / 5 |
| dates tunisiennes distinctes | au moins 2 | 1 / 2 |
| cohérence | au moins 2/3 des conversations du terme désignent le même concept (`Fraction`) | 3 sur 5 / 6 sur 9 |
| égalité au sommet | écartée | oui |
| collision | avec un label ou un synonyme publié d'un autre concept : écarté | oui |
| publications | au plus 10 par date tunisienne, **cumulées** (un crash puis une reprise ne dépassent pas) | 10 / 11 |
| évaluation | le jeu d'évaluation Dalila (#18) ne doit pas régresser | oui |

Les réglages (`DALILA_LEARNING_*`) **ne peuvent que durcir** ces bornes (`Field(ge=…)`, `Field(le=…)`).

## La nuit

`run_night(evaluator=…)` (obligatoire) : vider la boîte d'audit → purger les preuves de plus de 90 jours →
contrôler la date et prendre le jeton de clôture → mesurer la base → **mettre en scène** (`staged`, invisible des
visiteurs) → évaluer avec le jeu mis en scène visible de cette sonde seule → **promouvoir** ou rejeter en bloc.

- Sans évaluateur utilisable, la nuit **diffère** : rien n'est publié, la date n'est pas complétée, l'appel
  suivant recommence. Une reprise après crash relit la base et le jeu mis en scène persistés.
- Un seul travail à la fois : une ligne `claim` dont le jeton grandit à chaque prise ; toute écriture d'un run est
  conditionnée à son jeton, un worker dépossédé n'écrit rien (`ClaimLost`).
- Chaque décision porte un drapeau `audited` ; tout appel, de n'importe quelle date, audite d'abord celles qui ne
  le sont pas (clé de dédoublonnage : jamais deux fois).

## Annulation

`undo(terme, by=…)` (CLI : `python -m app.learning undo <terme> --by <identifiant>`) retire le synonyme **à
l'instant** (aucun cache) et **bloque le terme pour tout concept** : plus jamais proposé, preuves nouvelles
ignorées. Lever le blocage est hors périmètre (console #39). Annuler un terme encore mis en scène (pendant la
nuit) l'empêche d'être publié.

## Limites assumées

- **Le flux guidé ne voit pas encore le synonyme** : `dalila_conversation` n'appelle aucun mapping de concepts
  (`map_concepts` n'est appelé nulle part dans `dalila_conversation`, `dalila_widget`, `dalila_tools`). « Compris
  le lendemain » est prouvé sur le chemin consommateur public qui existe, `dalila_semantic.contract.map_concepts`
  (`tests/test_done_when.py`). Aucun visiteur ne voit encore ce match dans le flux guidé.
- **Empoisonnement résiduel** : un visiteur déterminé, sur plusieurs jours et avec au moins 5 conversations
  distinctes, peut encore faire apprendre un mot à un concept. Le risque est borné par les contrôles de collision,
  le plafond de 10 publications par nuit, la piste d'audit et l'annulation immédiate.
- **Synonymes en surcouche** : ils vivent dans `dalila_learning.synonyms`, pas dans le graphe, car
  `dalila_ontology.rebuild()` remplace tout le graphe. Le rebuild ne touche pas la table. Si la base tombe,
  `lookup` renvoie `[]` : un synonyme cesse d'être compris sans erreur visible (la classe de l'exception est
  journalisée, jamais son message).
- **L'heure de la nuit est lue au démarrage du worker** (`beat_schedule` construit une fois) : changer
  `DALILA_LEARNING_HOUR` / `DALILA_LEARNING_MINUTE` demande un redémarrage.
- Preuves : purge sur la date de saisie seulement ; un terme jamais résolu reste 90 jours. Les décisions ne sont
  jamais purgées (piste d'audit).

## Contrat

`capture`, `lookup`, `run_night`, `undo`, `health`, plus `MappingProbe` (l'évaluateur), `Decision`, `NightReport`.
`dalila_semantic` lit la surcouche par `lookup` ; `dalila_conversation` capture par `capture`.
