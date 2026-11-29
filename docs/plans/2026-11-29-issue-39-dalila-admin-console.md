# Plan #39 — Dalila : console d'administration

Objectif (« done when ») : un agent AFI corrige une entrée de connaissance sans développeur.

## Décisions

1. **Édition des connaissances = calque éditable dans `dalila_data`** (table `knowledge_edits`), jamais d'écriture dans
   `chatbot_knowledge` (classée `personal`). Chaque édition est versionnée, passée dans `guards`, auditée et annulable.
   Les lignes d'origine ne sont jamais modifiées.
2. **Pas de nouveau module agrégateur.** Chaque module propriétaire expose son adaptateur HTTP ; la page web agrège.
   Aucun nouvel import entre modules, aucune nouvelle entrée `registry.py` / `independence`.
3. **Moteurs, langues, statut des URL, ontologie = lecture seule** dans cette issue (aucune configuration éditable
   n'existe). L'édition de l'ontologie et des moteurs est hors périmètre (issue de suivi).
4. **Écrans sous `(dalila)`**, rôles `dalila_admin` + `afi_agent` (pas `(admin)`, réservé à `super_admin`).
5. **Les clés de site restent `dalila_admin` seul** (écriture) ; `afi_agent` lit la liste (préfixe seulement).

## Règle de revue du calque

Le hash `content_sha256` d'une ligne éditée change, donc le fichier de revue committé ne la couvre plus. **Une édition
faite par un humain authentifié EST la revue du calque** : l'identité (`by`) et l'horodatage sont conservés avec
l'édition, et l'événement d'audit la rattache à la personne. Une ligne inactive (`actif = false`) n'est jamais
ressuscitée par une édition. Les lignes non éditées se comportent exactement comme avant (fichier de revue vide = rien
n'est exporté).

## Règles de l'édition

- Texte passé dans `guards.redact_personal_data` ; si la rédaction **change** le texte (donnée personnelle détectée),
  l'édition est **refusée** (`personal_data`), rien n'est stocké. Jamais « rédigé puis enregistré ».
- Bornes (constantes, testées aux limites) : acteur 1..100 caractères, question 1..300, réponse 1..4000, mots-clés
  0..20 éléments de 1..50 caractères ; texte vide après `strip` refusé.
- Audit à la proposition et à l'annulation, détails bornés (identifiants et longueurs, jamais le texte). Échec d'audit :
  l'édition reste enregistrée, l'événement est rejoué au prochain appel (même comportement que `AuditPending` de
  `dalila_learning`).
- Annuler = marquer l'édition annulée ; le texte effectif est la dernière édition non annulée, sinon l'original.
  Double annulation et identifiant inconnu refusés.

## Unités (une par commit)

- U1 `dalila_data` : `propose_knowledge_edit`, `list_knowledge_edits`, `undo_knowledge_edit`, calque dans
  `list_knowledge_redacted`.
- U2 `dalila_learning` : adaptateur HTTP (journal d'apprentissage + annulation) ; `by` vient du principal.
- U3 `dalila_data` : adaptateur HTTP des éditions.
- U4 `dalila_widget` : adaptateur HTTP des clés (liste sans secret, émission avec secret une seule fois, révocation).
- U5 lecture seule : sources (`afi_agent` en lecture), ontologie, moteurs, langues.
- U6 câblage : `api.MODULES`, `access.py`, matrice littérale des tests d'accès.
- U7 frontend : page `(dalila)/dalila/admin`, composants, `web/lib/dalila-admin.ts`, messages fr/ar.
- U8 test « done when » de bout en bout.

## Interdit par les règles d'or

Aucun LLM ne produit ni ne reformule le texte, les seuils ou les scores ; aucune donnée personnelle brute stockée ou
envoyée à un modèle ; aucun texte brut dans l'audit ; aucun secret dans une liste, une réponse ou un journal après
l'émission ; rien d'appliqué automatiquement (chaque édition, annulation, révocation est une action humaine confirmée).

## Hors périmètre (issues de suivi)

Édition de l'ontologie, configuration éditable des moteurs et des langues, import en masse des connaissances.
