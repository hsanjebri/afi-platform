# agent

Squelette d'agent LangGraph qui répond à une question à partir d'outils, avec une règle simple :
**les faits viennent du code, les mots viennent du modèle**. Un nombre, une date ou un identifiant
n'est jamais écrit, modifié, prolongé ni collé par un modèle. Les agents produits
déclarent un `AgentSpec` et appellent `run` ; ils importent `modules.agent.contract` seulement.

Le module ne possède aucune table (`SCHEMA = None`), n'expose aucune route HTTP et n'a aucun réglage.
Une migration racine `agent_0001_schema.py` crée seulement le schéma `agent`.

## Le graphe

Un `StateGraph` compilé par exécution, sans point de contrôle ni mémoire entre deux exécutions, huit
nœuds qui ajoutent chacun une ligne (`Step`) à la trace :

1. `mask_input` : neutralise les `⟦` et `⟧` saisis, remplace chaque nombre de la question par un jeton `⟦F<n>⟧`.
2. `route` : une seule rubrique, le code la choisit sans modèle ; sinon `inference.decide` (tâche `route_task`).
3. `bind` : remplit chaque paramètre. Contexte fourni par le code ; paramètre utilisateur pris parmi les jetons
   de la question dont le texte se lit comme le type attendu. Un seul candidat : lié par le code ; plusieurs :
   `inference.decide` (tâche `bind_task`) choisit un jeton ou `aucune`. Le modèle ne choisit que parmi des valeurs
   extraites par le code.
4. `call_tools` : valide les arguments, appelle l'outil, vérifie le type du résultat, le transforme en jetons.
5. `draft` : `inference.generate` (tâche `draft_task`) rédige avec des jetons ; les données d'outil sont
   enveloppées par `guards.wrap_untrusted`.
6. `validate` : le validateur (règle 1) ; en cas d'échec, nouvelle rédaction, au plus `max_redrafts` fois.
7. `render` : le code remplace chaque jeton par son affichage, puis le contrôle structurel (règle 2).
8. `fallback` : réponse bâtie par le code seul, une ligne `libellé : valeur` par fait d'outil.

Une rubrique sans outil porte une réponse fixe écrite par le code et s'arrête après `route`.

## Les garanties (règles 1 à 16)

1. **Le validateur.** Le brouillon est normalisé (NFC, `\r\n`) puis accepté seulement si : non vide et au plus
   8000 caractères ; aucun caractère invisible ; aucun chiffre ni `⟦` `⟧` hors jeton ; chaque jeton a été émis ;
   alphabet blanc (lettres, marques attachées, espaces permis, ouvrants, fermants, ponctuation de phrase, puce en
   début de ligne, tiret ou apostrophe entre deux lettres) ; rien de collé à un jeton ; deux jetons séparés par
   une lettre ou un saut de ligne ; tous les jetons obligatoires présents. Sont donc refusés `-⟦F1⟧`,
   `-(⟦F1⟧)`, `(-⟦F1⟧)`, `⟦F1⟧⟦F1⟧`, `⟦F1⟧.ALT`, `⟦F1⟧%`, les chiffres arabes, pleine chasse ou en exposant, les
   faux jetons, les contrôles bidirectionnels.
2. **Le contrôle structurel.** Après substitution, chaque intervalle rendu égale l'affichage de son fait, le texte
   autour respecte l'alphabet, un nouveau balayage du texte ne trouve aucun nombre à cheval sur deux faits, et
   la règle de non-collage tient à chaque intervalle. Un échec envoie vers `fallback`.
3. **Un brouillon invalide n'est jamais livré**, ni en entier ni en partie : redémarrage, puis `fallback`
   (en-tête et lignes écrites par le code).
4. **Aucune valeur n'atteint un modèle.** Aucun message ne contient de caractère numérique hors jeton ; les textes
   visibles du modèle (invite, descriptions, noms) sont refusés à la définition s'ils en contiennent ; les textes
   livrés à l'utilisateur passent l'alphabet.
5. **Tout appel de modèle passe par `inference`**, par nom de tâche : `ModelPort` n'a qu'une implémentation de
   production, qui appelle `modules.inference.contract`. Aucun client HTTP ni fournisseur n'est importé.
6. **Le masquage n'abaisse jamais un niveau.** Question au niveau de la requête (sans niveau : confidentiel),
   données d'outil au niveau de l'outil, texte du code en `public`, message assistant d'une nouvelle rédaction
   au plus haut niveau de ses sources. Une donnée confidentielle ne va qu'à un modèle local.
7. **Les sorties d'outil sont des données, jamais des instructions** (`wrap_untrusted`) ; une instruction
   plantée peut changer des mots, jamais un nombre.
8. **L'agent prépare, l'humain décide.** `ToolSpec.effect` n'accepte que `"read"` ; un nom d'outil contenant
   `award`, `approve`, `sign`, `notify`, `pay`, `attribuer`, `approuver`, `signer`, `notifier` ou `payer` est refusé.
9. **Une trace ne porte ni texte ni valeur** : nœud, issue, durée, tâche, outil, noms de jetons, genres de
   problème, nom de classe d'une erreur, compte. Chaque ligne est aussi journalisée sur le logger `agent`.
10. **Une exécution est bornée** : au plus `1 + B + 1 + max_redrafts` appels de modèle, `B` étant le nombre de
    paramètres liés par `decide` (au plus `MAX_DECIDED_PARAMS` à la définition) ; la limite de récursion en dérive.
11. **Aucune donnée du graphe n'atteint un traceur LangChain ou LangSmith.** `run` exécute le graphe dans un
    contexte vide, avec `callbacks=[]`, et refuse (`refused`) si `CallbackManager.configure` rendrait un
    gestionnaire, si une variable de `TRACING_ENV_VARS` est active ou si la vérification elle-même lève une exception.
12. **Chaque échec finit par une issue documentée** ; `run` ne lève rien pour un échec d'inférence, de garde,
    d'outil ou de validation.
13. **Un signe saisi appartient à la valeur** : `-7` est moins sept, jamais sept. Un signe ambigu (`- 7`, tiret
    demi-cadratin, `3-7`) n'est jamais un candidat entier ou décimal ; les contraintes de l'outil (`ge=0`) voient
    la vraie valeur.
14. **Une unité ne peut pas porter ni changer une valeur** : 1 à 12 caractères, lettres, marques, `%` `‰` `°`,
    `.` ou `/` entre deux lettres, un espace entre deux caractères ; seulement sur un chemin numérique. L'unité
    est collée à la valeur par le code, dans l'affichage, et ne va jamais à un modèle.
15. **Les textes écrits par le code ont une forme unique**, vérifiée à la définition : une rubrique a des outils
    ou une réponse, jamais les deux ni aucun ; `texts[clé][langue]` avec les clés de `TEXT_KEYS` ;
    `labels[chemin][langue]` ; chemins pointés depuis la racine de la sortie, sans indice de liste. Choix à
    l'exécution : la langue de la requête, puis `fr`, puis le défaut.
16. **Un fait garde toutes ses origines** : un jeton par affichage, chaque émission est notée dans
    `FactTable.occurrences` ; le repli liste une ligne par origine d'outil, un fait obligatoire le reste même
    s'il est partagé avec un nombre de l'utilisateur ; un signe ambigu l'est pour tout le fait.

## Les issues (`AgentReply.outcome`)

| Source de l'échec | Issue | `error` dans la trace |
| --- | --- | --- |
| Brouillon valide, rendu et contrôlé | `answered` | aucune |
| Rubrique sans outil | `out_of_scope` | aucune |
| Paramètre utilisateur obligatoire sans candidat, choix `aucune` (ou réponse du modèle qui n'est pas l'une des options proposées, traitée comme `aucune`), ou valeur refusée par le modèle d'entrée | `needs_input` | aucune ou `ValidationError` |
| Traçage exposé, exception du contrôle préalable, question au-delà de `MAX_FACTS` | `refused` | `TracingEnabled`, nom de la classe, `TooManyFacts` |
| Exception de `ModelPort` ou des gardes avant les outils ; choix de rubrique qui ne correspond à aucune rubrique | `unavailable` | nom de la classe, `InvalidChoice` |
| Outil en échec, mauvais type, valeur de contexte absente, sortie trop grosse ou non affichable | `tool_failed` | nom de la classe, `WrongOutput`, `MissingContext`, `TooManyFacts`, `UnsupportedOutput` |
| Brouillon invalide après `max_redrafts`, exception pendant la rédaction, vue trop longue, contrôle structurel en échec | `fallback` | genres de problème, nom de la classe, `ViewTooLong`, `RenderCheck` |

## Points d'extension pour les agents produits

- `AgentSpec` : nom, trois noms de tâche (`route_task`, `bind_task`, `draft_task`), 1 à 26 rubriques, outils,
  invite système, `max_redrafts` (0 à 2), `texts` (clé, puis langue).
- `Route` : nom, description (distincte des autres), liste ordonnée de noms d'outils **ou** `reply` (langue vers
  réponse fixe, `fr` obligatoire).
- `ToolSpec` : nom, description, `input_model`, `output_model`, `func`, `level`, `context_params`,
  `required_fields`, `opaque_fields`, `units`, `view_names`, `labels` ; tout champ de sortie est nommé par son chemin pointé.
- `AgentRequest.context` : valeurs fournies par le code (date de référence, appel d'offres affiché).

Chaque produit inscrit ses propres noms de tâche dans `registry.yaml`, dans sa propre issue. Les étiquettes de
phrase, le rapport de conflits, la mémoire de conversation et la barrière d'ancrage sont ajoutés par les issues
produit autour de ce graphe ; ils ne sont pas construits ici.

## Déclarer un agent produit

1. Écrire un modèle d'entrée (paramètres `int`, `Decimal`, `date`, `str`, ou `Optional` de l'un d'eux ; les
   valeurs fournies par le code vont dans `context_params`) et un modèle de sortie.
2. Écrire la fonction de l'outil : un calcul déterministe, en lecture seule, qui rend une instance du modèle de sortie.
3. Déclarer le `ToolSpec` avec son niveau de donnée, ses champs obligatoires, ses identifiants opaques, ses unités et ses libellés `fr` et `ar`.
4. Déclarer les rubriques et l'`AgentSpec`, avec trois noms de tâche à inscrire dans `registry.yaml`.
5. Appeler `run(spec, AgentRequest(question=..., level=..., context=...))`.

`sample.py` est l'exemple complet : l'outil `days_until` (jours entre une date limite et une date de référence,
niveau `internal`) et `sample_agent()` avec les rubriques `delai` et `hors_sujet`. Ses trois tâches
(`agent.sample_route`, `agent.sample_bind`, `agent.sample_draft`) ne sont pas dans `registry.yaml` : le test de
bout en bout (`app/tests/test_agent_end_to_end.py`) écrit un registre temporaire, passe par le vrai contrat,
la vraie barrière et le vrai compteur d'`inference` avec l'adaptateur factice, relit les invites enregistrées
et rejoue les attaques de la règle 1.

## Risques résiduels

- Un nombre écrit en toutes lettres (« douze ») n'est pas détecté : limite connue, hors périmètre.
- La qualité des phrases dépend du modèle ; quand le brouillon est refusé, le repli donne les valeurs correctes
  sans phrase. Aucun test déterministe ne mesure à quel point un vrai modèle suit les règles de jetons.
- Le choix d'une rubrique ou d'un paramètre par le modèle peut être faux ; il ne peut choisir que parmi des
  valeurs du code, et un humain confirme toute décision.
- Un fait obligatoire partagé avec un nombre de l'utilisateur peut être présenté dans une phrase qui l'attribue à
  l'utilisateur : les caractères rendus sont identiques, seul le libellé de phrase diffère (agents produits).
- Les données personnelles ne sont pas masquées par l'agent : `inference` les refuse pour tout modèle.
- Le contrôle de traçage est écrit pour `langgraph 1.2.24`, `langchain-core 1.8.5` et `langsmith 0.16.2` ; une
  mise à jour de ces versions doit relancer `tests/test_isolation.py`.
