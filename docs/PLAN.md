# Plan de construction : socle commun, Dalila et Rassed

Version du 27 novembre 2026. Ce plan découpe le document d'architecture de l'équipe
(« AFI Agentic Hackathon — Architecture of both projects ») en lots de travail, en deux phases par
produit, toutes deux à livrer pour le 29 novembre 2026. Il ne répartit pas encore le travail entre
les personnes : ce sera fait une fois le plan validé, puis chaque lot deviendra une issue GitHub et
une issue kata.

- **Phase 1 (MVP)** : le parcours de démonstration fonctionne de bout en bout, sur les vraies données.
- **Phase 2 (produit complet)** : tout ce que le document décrit, plus l'observabilité.

## 1. Décisions prises

| Sujet | Décision |
| --- | --- |
| Ambition | Deux produits complets, pas deux maquettes ; deux phases chacun, toutes deux pour le 29 novembre |
| Profondeur du socle | Tel qu'écrit dans le document (comptes sur invitation, traces par module, Langfuse, rejeu, scanner sortant) |
| Modèles | LunaRoute fonctionne : clé et identifiants de modèles disponibles |
| Contrats des modules | Le document l'emporte : les contrats ébauchés de `inference`, `guards` et `identity` sont réécrits avant tout usage |
| Dalila, données | `afi.sql` est chargé et complet (vues `carte_v_*`, lots, coordonnées, base de connaissances) |
| Dalila, canaux du MVP | Site web avec carte, widget intégrable (avec le point d'accès de compatibilité), voix en direct |
| Dalila, langues du MVP | Les 8 langues, les 3 dialectes maghrébins et l'arabizi dès la phase 1 |
| Dalila, ontologie | Ontologie dans Fuseki et boucle d'apprentissage dans le MVP |
| Rassed, données de démo | Données réelles pseudonymisées : dates et étapes réelles, noms remplacés par des codes, montants masqués ou arrondis |
| Rassed, J120 | Formule AFI : ouverture + 121 jours, règle étiquetée contractuelle, les 120 jours légaux affichés à côté |
| Rassed, corpus juridique | Décret 2014-1039 et ses modifications en français et en arabe, guides ONMP ; version du CCAG à confirmer |
| Rassed, MVP | Agent et questions juridiques, écrans, projets de documents avec barrière de confiance, veille réglementaire et OCR |
| Support du plan | Ce fichier, puis issues GitHub et kata |
| Présentation | Le comité d'organisation autorise l'équipe à présenter les deux cas d'usage |
| Périmètre de livraison | Le hackathon seulement : tout se construit en images Docker, sauf les interfaces mobiles ; le déploiement chez l'AFI se discutera après |
| Dépôt | Le dépôt GitHub est public : aucune donnée AFI, même pseudonymisée, n'entre dans git |

## 2. État du dépôt au 27 novembre

Vérifié : 125 tests passent, 24 sont ignorés faute de données AFI sur la machine et en CI ; les trois
règles `import-linter` sont respectées.

| Zone | État | Détail |
| --- | --- | --- |
| Squelette du monolithe | Construit | Trois points d'entrée, noyau, santé par module, `import-linter`, CI, Compose |
| `proc_rules` | Presque complet | Catalogue YAML, jalons J120, pénalité plafonnée à 5 %, article 50, niveaux d'alerte |
| `proc_contracts` | Partiel | Lots, plan, événements confirmés par un humain, alertes calculées, stockage SQL |
| `proc_or` | Construit | Risque Monte Carlo, chemin critique, ordonnanceur CP-SAT, « et si », routes API |
| `proc_importers` | Construit pour Excel | Plan et tableau de suivi ; pas d'OCR |
| Modules communs et `proc_legal`, `insights` | Ébauches | Les contrats existent, les services lèvent `NotImplementedError` |
| Agent, barrière de confiance, documents, veille | Absent | |
| Web, widget, mobile | Absent | Dossiers réservés |
| Dalila | Absent | Aucun module, ni Fuseki ni PostGIS dans Compose |

Défauts de l'existant à corriger (repris dans les lots ci-dessous) :

1. Un nouvel import Excel remplace tous les lots et efface les dates saisies par les agents.
2. Les alertes sont calculées à la demande et jamais enregistrées : ni destinataires, ni statut, ni accusé de lecture.
3. Le bus d'événements vit dans un seul processus : ce que publie `worker` n'atteint jamais `api`.
4. ~~Le suivi couvre 7 étapes, pas les 9 phases du cahier des charges~~ : traité par #56 (R2-01), table `proc_contracts.record_entries` et dossier de marché en neuf phases (liste des phases à confirmer, `docs/plans/2026-11-28-issue-56-contract-record.md`) ; restent les écrans et les délais des art. 101 à 104.
5. Le comptage en jours ouvrables, les jours fériés et les suspensions n'existent pas ; presque tous les délais du décret sont `to_confirm`.
6. L'article 72 part de la date de soumission au lieu de la réception du dossier complet.
7. Aucune route n'est protégée, rien n'écrit dans le journal d'audit, les tables sont créées à l'exécution sans migrations.
8. Le noyau commun porte des noms Rassed : préfixe `RASSED_`, base nommée `rassed`.
9. Les 24 tests qui lisent les données AFI ne tournent jamais en CI.

## 3. Ordre de construction

Chaque produit dépend du socle ; à l'intérieur du socle, tout dépend de `inference` et de `guards`.

1. **Vague 0, contrats.** Réécrire les contrats des modules communs selon le document. Dès qu'ils sont
   figés, tout le reste se construit en parallèle contre ces contrats.
2. **Vague 1, socle minimal.** `inference` (registre, adaptateur LunaRoute, barrière, repli), `guards`,
   `identity` avec comptes de démonstration, migrations, bus sur Redis, coquille web.
3. **Vague 2, MVP des deux produits**, en parallèle.
4. **Vague 3, phase 2** : fonctions restantes, observabilité, évaluation.

Identifiants des lots : `S` socle, `D` Dalila, `R` Rassed ; `1` ou `2` pour la phase.

## 4. Socle commun

### Phase 1

| Lot | Contenu | Terminé quand |
| --- | --- | --- |
| S1-01 Contrats | Réécrire `inference` (tâches `generate`, `stream`, `decide`, `embed`, `transcribe`, `speak` ; quatre niveaux de données ; habilitation par modèle), `guards` (pseudonymes, scanner sortant), `identity` (rôles du document), `audit` | Les contrats correspondent au document et les tests de contrat passent |
| S1-02 Noyau neutre | Réglages communs sans préfixe `RASSED_`, base renommée, un schéma par module, migrations Alembic par module | `alembic upgrade head` crée tous les schémas sur une base vide |
| S1-03 Bus d'événements | Transport Redis pour les événements entre `api`, `worker` et `voice`, gestionnaires dans `worker` | Un événement publié par `worker` est reçu par un abonné d'un autre processus |
| S1-04 Inference | Registre YAML des tâches, adaptateur LunaRoute, décisions typées avec probabilités, repli par tâche, cache Redis, compteur par tâche et par modèle, classes prioritaire et arrière-plan | Une tâche change de modèle par configuration ; une panne simulée bascule sur le repli |
| S1-05 Protection des données | Étiquette de niveau à l'entrée par règle, pseudonymisation avec table de correspondance, barrière qui bloque par défaut, scanner sortant, journal « ce qui a quitté l'AFI » | Un texte confidentiel est bloqué et tracé ; les tests de fuite à marqueurs passent |
| S1-06 Identité | Super administrateur créé au premier lancement, invitations à usage unique, mot de passe argon2, sessions, rôles, protection de chaque route | Aucune route métier ne répond sans session ; un rôle non autorisé reçoit un refus |
| S1-07 Audit | Écriture de qui, quoi, sources, calcul et validation par chaque module | Chaque action de démonstration laisse une ligne consultable |
| S1-08 Langue | Détection des 8 langues et des dialectes, conversion de l'arabizi, réécriture dans la langue et l'écriture du visiteur | Le jeu de test en 8 langues atteint le seuil fixé en S1-11 |
| S1-09 Recherche | Plongements BGE-M3 dans la plateforme, pgvector, recherche hybride avec citation de la source | Une question retrouve le bon passage avec son lien ou son article |
| S1-10 Coquille web | Next.js, next-intl avec arabe en RTL, connexion, mise en page console, thème de la charte AFI | Les trois espaces `(dalila)`, `(rassed)` et `(admin)` s'ouvrent derrière la connexion |
| S1-11 Jeu de test | Questions en 8 langues pour Dalila, questions juridiques pour Rassed, script de mesure | Un rapport d'exactitude par langue et par tâche sort d'une commande |
| S1-12 Images Docker | Une image plateforme (points d'entrée `api`, `worker`, `voice`) et une image `web` qui sert aussi le script du widget ; Compose complet avec `postgres` (PostGIS, pgvector), `redis`, `fuseki` ; build des images en CI | `docker compose up` démarre les deux produits sur une machine vierge, données chargées par une commande |
| S1-13 Données de test en CI | Jeu synthétique à la forme des fichiers AFI | Les 24 tests aujourd'hui ignorés tournent en CI |

### Phase 2

| Lot | Contenu | Terminé quand |
| --- | --- | --- |
| S2-01 Traces par module | Span OpenTelemetry `module.operation` à chaque appel de contrat, journaux JSON avec module et identifiant de requête, métriques par module | Une requête se suit de bout en bout à travers les modules |
| S2-02 Langfuse | Instance auto-hébergée, invites masquées uniquement | Chaque appel de modèle y apparaît, sans donnée confidentielle |
| S2-03 Rejeu et évaluation | Enregistrement masqué de chaque appel, rejeu sur un autre modèle, comparaison qualité et coût | Un changement de registre est précédé d'un rapport de rejeu |
| S2-04 Pages d'administration | Par module : derniers appels, erreurs, latence p95, niveau de journal modifiable à chaud | Un module en défaut se repère depuis la console |
| S2-05 Identité complète | Code d'authentification à 6 chiffres, verrouillage après 5 échecs, réinitialisation, journal des connexions, envoi des invitations par courriel | Le parcours complet d'invitation fonctionne sans copier le lien |
| S2-06 Adaptateurs de secours | Adaptateurs Anthropic et OpenAI écrits et testés, éteints dans le registre | Basculer une tâche prend une ligne de configuration |
| S2-07 Limites et coûts | Plafond de requêtes simultanées par tâche, tableau des coûts par tâche et par modèle | Les tâches de nuit ne prennent jamais un créneau prioritaire |
| S2-08 Langfuse dans Compose | Service Langfuse ajouté à Compose avec son stockage | La pile d'observabilité démarre avec le reste |

## 5. Projet 1 : Dalila

### Phase 1 (MVP) : site avec carte, widget, voix, 8 langues, ontologie, apprentissage

| Lot | Contenu | Terminé quand |
| --- | --- | --- |
| D1-01 Données AFI | Import reproductible de `afi.sql` par pgloader, schéma propre au module, géométries PostGIS, connecteur avec source configurable | Une commande reconstruit la base Dalila à partir du dump |
| D1-02 Outils métier | Recherche et regroupement de lots, proximité (port, aéroport, gare), classement, fiches de service, incitations, qualification de projet | Chaque outil renvoie des faits calculés, testés sur des cas réels |
| D1-03 Règles d'activité | OCR des 25 cahiers des charges de zone en table d'activités autorisées et interdites ; contrôle d'activité et de voisinage | Les zones de démonstration sont vérifiées à la main |
| D1-04 Ontologie | Neuf classes, propriétés clés, synonymes `skos:altLabel` dans toutes les langues, chargement dans Fuseki, contrôle de cohérence HermiT | Une requête SPARQL relie « 9at3a », « terrain », « plot » et « أرض » au même concept |
| D1-05 Module sémantique | Présélection BGE-M3 puis décision, requêtes SPARQL, recherche sur la base de connaissances | Les trois traces du document passent |
| D1-06 Conversation | État du dialogue, questions guidées à choix, mémoire par appareil, balises `[[ZONE]]`, `[[LOT]]`, `[[CHOIX]]`, `[[PDF]]` | Une conversation guidée complète aboutit à trois lots classés |
| D1-07 Agent | Graphe LangGraph en huit étapes ; nombres et identifiants remplacés par des jetons avant rédaction, puis validés ; barrière d'ancrage | Aucun prix, date ou identifiant ne change entre l'outil et la réponse |
| D1-08 Sources | Lecture des URL et PDF configurés, texte gardé avec son lien, statut et échecs, barrière anti-injection | Une page piégée est traitée comme donnée et signalée |
| D1-09 Site web | Carte MapLibre des zones et lots avec statuts, conversation à côté, 8 langues, RTL | La demande en arabizi de la démonstration affiche trois lots sur la carte |
| D1-10 Widget | Composant web en Shadow DOM, clé par site, `Dalila.setContext`, point d'accès de compatibilité `POST /carte/chatbot` | Une balise `script` suffit sur une page tierce ; l'ancien format répond |
| D1-11 Voix | Agent LiveKit dans le processus `voice`, transcription par langue, voix Azure, texte reconnu montré avant traitement, consentement, aucun audio gardé | Une demande parlée en derja reçoit une réponse parlée |
| D1-12 Apprentissage | Collecte des candidats, anonymisation, proposition, contrôles automatiques, publication ou rejet, annulation | Un synonyme appris la nuit est compris le lendemain et peut être annulé |
| D1-13 Capture des événements | Tous les événements Insights enregistrés dès le premier jour, y compris pour les vues de phase 2 | Chaque recherche laisse un événement structuré, sans texte de message |
| D1-14 Insights, quatre vues | Demande et offre, demande non satisfaite, tendances par secteur, questions sans réponse ; règle des 5 sessions | Le tableau de bord s'affiche à partir des synthèses nocturnes |

### Phase 2

| Lot | Contenu | Terminé quand |
| --- | --- | --- |
| D2-01 Application mobile | Expo pour iOS et Android, appui pour parler et mains libres ; seule partie livrée hors image Docker | L'application installe et répond sur les deux systèmes |
| D2-02 API publique | REST, SSE, OpenAPI, clés par intégrateur limitées par domaine et par débit, SDK TypeScript et Python, serveur MCP | Un intégrateur externe appelle Dalila avec sa clé |
| D2-03 Console d'administration | Journal d'apprentissage avec annulation, édition de l'ontologie et des connaissances, statut des URL, moteurs, langues, canaux, clés | Un agent AFI corrige une connaissance sans développeur |
| D2-04 Insights, suite | Parcours de l'investisseur, origine et langue, canaux, notoriété des incitations, note hebdomadaire | La note du lundi se génère seule |
| D2-05 Insights, fin | « Interroger les données », budget et prix, démarches confuses, pics d'intérêt, prévision de la demande | Une question chiffrée reçoit une réponse calculée par le code |
| D2-06 Étude de projet | PDF d'étude de projet en WeasyPrint, y compris en arabe | Le PDF sort dans la langue du visiteur |
| D2-07 Analyse de conversation | Profil, intention, étape, sentiment par modèle de décision | Les champs alimentent le parcours de l'investisseur |
| D2-08 Mesure | Exactitude par langue, comparaison des trois modèles de décision, seuils par décision | Les seuils du registre viennent des mesures |

## 6. Projet 2 : Rassed

### Phase 1 (MVP) : agent juridique, écrans, documents en projet, veille et OCR

| Lot | Contenu | Terminé quand |
| --- | --- | --- |
| R1-01 Import sûr | Import par fusion : les dates confirmées par un humain ne sont jamais écrasées ; pseudonymisation des noms et masquage des montants pour la démonstration | Un second import garde les étapes saisies ; aucun nom réel sur l'environnement hébergé |
| R1-02 Règle J120 | Ouverture + 121 jours, contractuelle, avec les 120 jours légaux affichés à côté | Nos dates égalent celles du tableau AFI |
| R1-03 Comptage des délais | Jours calendaires et ouvrables, jours fériés tunisiens, suspensions validées par document daté | Chaque délai du catalogue se calcule, bornes testées |
| R1-04 Catalogue confirmé | Vérifier chaque règle `to_confirm` sur le texte consolidé du décret ; bornes de l'article 50 ; orientation vers la bonne commission | Chaque règle active cite l'article et la version lus |
| R1-05 Article 72 | Événement « dossier complet reçu », validé par une personne autorisée, comme déclencheur | Le délai de 20 jours part de la bonne date |
| R1-06 Alertes enregistrées | Table des alertes avec échéance, niveau, destinataires, statut ; ordonnanceur quotidien ; lien vers la règle et le calcul | Une alerte se lit, se prend en compte et garde son historique |
| R1-07 Corpus juridique | Découpage du décret (FR et AR) et des guides ONMP par article, avec version, date d'effet et rang ; recherche avec citation | `get_article("50")` renvoie le texte et sa version dans les deux langues |
| R1-08 Agent | Graphe LangGraph : routage, entité visée, nature du marché, outils (règles, contrats, RO, juridique), étiquette par phrase (légal, contractuel, interne, recommandation), signalement des conflits | La question à 350 000 dinars de la démonstration reçoit procédure, commission, article et version |
| R1-09 Barrière de confiance | File des actions à effet extérieur, validation, modification ou rejet par une personne habilitée ; aucun outil pour attribuer, éliminer, signer, notifier ou payer | Une lettre de rappel attend en « projet à valider » et rien ne part sans validation |
| R1-10 Projets de documents | Modèles Word remplis par le code (liste de contrôle d'ouverture, procès-verbal, lettre de pénalité, rappel), tampon « projet à valider » | Les documents confidentiels sont produits sans appel de modèle |
| R1-11 Insights | Liste de surveillance des expirations, état du portefeuille, goulot par étape, plan et réalité ; séries des graphiques en R1-17 | Les quatre vues lisent `proc_contracts` et `proc_or`, résultats étiquetés « simulé » |
| R1-12 Écrans | Tableau de bord (mise en page de la section 6.1 : frise en haut, liste de surveillance avec un petit cadran des 120 jours par ligne en dessous), dossier d'appel d'offres, assistant juridique, planification des séances avec curseurs | Le scénario de trois minutes se joue entièrement à l'écran, en français et en arabe |
| R1-13 Veille réglementaire | Lecture quotidienne de marchespublics.gov.tn, résumé, mise en attente jusqu'à validation par l'administrateur juridique | Une nouvelle publication apparaît en attente, jamais appliquée seule |
| R1-14 OCR | Tesseract dans la plateforme pour les documents scannés en arabe ; modèle de vision pour les seuls documents publics | Un scan confidentiel ne quitte jamais la plateforme |
| R1-15 Zone et direction par marché | Table qui rattache chaque marché à une zone (liste des zones tirée des données de Dalila, lue par contrat) et à une direction, validée par une personne | Les quatre filtres (période, zone, procédure, direction) fonctionnent sur les 39 marchés |
| R1-16 Rapprochement plan et suivi | Règles de la section 6.1 : consultations exclues, type et zone identiques, similarité de titre normalisé, montant en départage, lots et relances regroupés ; liens confirmés une fois par un agent et conservés ; groupe « non lié » avec motif | Un nouvel import ne redemande que les nouvelles lignes ; aucune ligne de travaux n'est liée à sa ligne de suivi et contrôle |
| R1-17 Séries des graphiques | Dans `insights` : frise par lot (ouverture, J120, aujourd'hui, 10e, 50e et 90e centiles de signature, dépassement), cumul prévu, approuvé et signé, répartition des durées par étape, écarts prévu et réel par étape ; titres calculés par le code en français et en arabe ; instantané de la simulation avec date et graine ; variante « scénario » | Chaque graphique lit une seule fonction du contrat ; aucun chiffre ni titre ne vient d'un modèle |
| R1-18 Graphiques du tableau de bord | Les quatre graphiques en Recharts, lien « voir les données », filtres, axe du temps inversé en arabe, état jamais indiqué par la seule couleur, mention « simulé » | Le tableau de bord de la section 6.1 s'affiche en français et en arabe sur les données réelles pseudonymisées |
| R1-19 Frise avant et après | Sur l'écran de planification, la même frise montre la bande actuelle et la bande sous scénario, avec les marchés sauvés marqués | Ajouter une séance par le curseur déplace les bandes à l'écran |

### 6.1 Tableau de bord : graphiques de la phase 1

Mise en page : titre et filtres ; frise sur toute la largeur ; puis signés (plan et réalité) à côté
des durées par étape ; puis prévu et réel par marché à côté des projets en attente de validation et
du détail de la liste de surveillance.

| Graphique | Décisions |
| --- | --- |
| 1. Frise de validité des offres | Une barre par lot, de l'ouverture au J120 (ouverture + 121 jours) ; ligne « aujourd'hui » ; bande du 10e au 90e centile de la date de signature simulée ; seule la partie de la bande après le J120 est rouge orangé ; lots déjà expirés en tête, barre prolongée en rouge orangé jusqu'à aujourd'hui avec le nombre de jours dépassés, sans bande |
| 2. Signés : plan et réalité | Trois lignes cumulées sur 2026 : prévus signés (mois de notification du plan, « لتبليغ الصفقة »), réellement approuvés par le conseil, réellement signés ; l'absence de dates de signature dans les données AFI apparaît comme un constat ; consultations hors du graphique |
| 3. Durée par étape | Une ligne par étape ; plage typique seulement à partir de 5 cas terminés, sinon un point par cas ; nombre de cas écrit sur la ligne ; durées négatives exclues et listées comme anomalies de données |
| 4. Prévu et réel par marché | Sélecteur d'étape ; par défaut le lancement, lu dans le tableau de suivi (« Date d'insertion sur le Plan Prévisionnel Annuel », « Date réelle d'insertion sur TUNEPS », « Difference »), sans rapprochement ; les autres étapes ne couvrent que les marchés liés au plan |

Règles de rapprochement entre le plan et le tableau de suivi (R1-16) :

1. La feuille des consultations (الإستشارات) est exclue : achats hors appels d'offres, numérotés à part.
2. Un lien n'est proposé que si le type et la zone sont identiques. Le type vient du préfixe du titre :
   travaux (أشغال), suivi et contrôle (مهمة إدارة و تنسيق و مراقبة), étude (دراسة), acquisition (اقتناء).
3. Les candidats restants sont classés par similarité de titre après normalisation : retrait de
   « من ولاية … », « للمرة … », des parenthèses et des signes diacritiques. Le montant (estimation
   du plan contre montant du contrat) départage.
4. Les lots (القسط 1, 2, …) sont regroupés sous la référence de leur appel d'offres ; les relances
   (للمرة الثانية, الثالثة, الرابعة) se rattachent à la même ligne du plan : une ligne peut porter
   plusieurs appels d'offres.
5. Un agent des marchés confirme les liens proposés une fois ; pour la démonstration, un coéquipier
   le fait sur les fichiers réels de l'AFI.
6. Les lignes non liées restent visibles, chacune avec son motif : pas de plan pour les fournitures,
   hors plan (غير مبرمج بالمخطط), ou aucune correspondance.

### Phase 2

| Lot | Contenu | Terminé quand |
| --- | --- | --- |
| R2-01 Neuf phases | Tables et événements pour offres, séances de commission, contrat, ordres de service, décomptes, avenants, réceptions, garanties | Un marché se suit de la planification au règlement définitif |
| R2-02 Délais d'exécution | Articles 101 à 104 actifs : réception, paiement, règlement définitif | Chaque événement d'exécution déclenche ses échéances |
| R2-03 Données d'exemple | Contrats d'exécution anonymes créés par nous, clairement étiquetés | L'exécution se démontre sans donnée AFI manquante |
| R2-04 Pénalités de bout en bout | Retard saisi, pénalité plafonnée, lettre en projet, exposition totale | La vue d'exposition additionne les pénalités en cours |
| R2-05 Contrôle de dossier | Pièces et clauses manquantes (articles 29 et 30), type de document à l'import | Un dossier incomplet est signalé, jamais déclaré complet |
| R2-06 Préparation de l'évaluation | Tableaux comparatifs et signalement d'anomalies, sans jamais désigner un attributaire | Le comité reçoit un tableau, la décision reste la sienne |
| R2-07 Insights, suite | Quatre graphiques sur données d'exemple étiquetées : charge des commissions (dossiers par séance en colonnes, ligne de capacité), exposition aux pénalités (une barre par contrat en retard, plafond de 5 % marqué), budget engagé et payé (deux lignes cumulées), carte d'avancement (zones colorées selon le retard) ; note hebdomadaire | Chaque graphique porte la mention « données d'exemple » ; la note du lundi se génère seule |
| R2-08 Insights, fin | Prévision d'achèvement : par zone, plage de dates de fin probables tirée du chemin critique ; « interroger les données » | « Combien de marchés en retard à Kairouan ? » reçoit un chiffre calculé |
| R2-09 Voix | Mode vocal tunisien pour la Direction générale, réutilisant le module de Dalila, limité aux questions générales tant que le fournisseur n'est pas autorisé | Les trois commandes vocales du document pilotent l'écran |
| R2-10 Référentiel juridique | Versions, liens de modification, notes internes inactives jusqu'à réception, validation des règles internes | Une règle interne ne s'active qu'après validation |
| R2-11 RO, suite | Ordonnancement du plan annuel sous capacité, affectation par charge, paiements dans les limites de l'article 103 | Chaque modèle renvoie une proposition expliquée |
| R2-12 Export | Export Excel du suivi au format AFI | L'AFI retrouve son tableau, à jour |

## 7. Risques et points ouverts

| Sujet | Effet | Réponse prévue |
| --- | --- | --- |
| Deux produits complets en deux jours | Le périmètre dépasse largement ce qui est construit aujourd'hui ; risque de deux produits inachevés | Chaque phase 1 est jouable seule ; si le temps manque, on retire d'abord D2-01, D2-02, R2-11, puis les vues Insights de fin |
| Taille de l'équipe non fixée | Le parallélisme du plan n'est pas vérifié | Répartir après validation ; les contrats de la vague 0 permettent de travailler sans se bloquer |
| Dépôt public | Toute donnée AFI poussée par erreur serait visible de tous | Données hors de git (`.gitignore`), jeu synthétique pour la CI (S1-13), images construites sans données |
| Politique de données de LunaRoute non écrite | Des données internes pourraient sortir du périmètre autorisé | Niveau interne seulement après accord écrit ; le confidentiel reste bloqué |
| Notes internes AFI manquantes | La règle des 15 jours et le manuel de l'article 51 restent inactifs | Règles marquées inactives, affichées comme telles |
| Version du CCAG non confirmée | Citations d'exécution incertaines | Étiquette « à confirmer » sur ces règles |
| 39 appels d'offres en 2026 | Les pourcentages de risque reposent sur peu de données | Méthode montrée, résultats étiquetés « simulé » |
| Modèles de décision entraînés surtout en anglais | Mauvaise langue ou mauvais routage sur le derja et l'arabizi | Normaliser l'arabizi d'abord ; seuils par décision issus de D2-08 ; repli sur un modèle de texte |
| Quota de la clé d'essai Cohere | La voix en derja s'arrête pendant la démonstration | Compteur d'appels, bascule sur Azure, réserve pour le jour de démonstration |
| Questions du jury inconnues | Exactitude non mesurable à l'avance | Jeu de test en 8 langues construit en S1-11 |

Questions à trancher avant de créer les issues :

1. Combien de personnes construisent, et qui prend le socle ?
2. Les jours fériés et le calendrier des séances de commission et du conseil : l'AFI les fournit-elle, ou garde-t-on nos hypothèses étiquetées ? (laissé ouvert pour l'instant)

Questions pour l'AFI, non bloquantes :

1. Le plan des fournitures manque dans le fichier du plan, alors que le tableau de suivi compte 11 appels d'offres de fournitures.
2. Ajouter désormais le numéro de ligne du plan (رقم) comme colonne du tableau de suivi.
3. Relecture par l'AFI des liens plan et suivi que nous avons confirmés.
4. Les dates de signature, absentes du tableau de suivi.
5. La liste des directions, nécessaire au filtre par direction.

Reporté après le hackathon, hors de ce plan : hébergement et déploiement chez l'AFI (serveur AFI,
installation sans Docker, coffre de pseudonymes), connecteur en lecture seule vers la base MariaDB
de l'AFI, accord de l'AFI sur les données visibles en environnement hébergé.

## 8. Suite

1. Valider ou corriger ce plan.
2. Répartir les lots entre les personnes.
3. Créer une issue GitHub et une issue kata par lot, avec un parent par produit et par phase.
