# Rassed : briefing audio du matin en 60 secondes

- **Issue :** #88 (features · rassed · wave-2)
- **Plan item :** plan fusionné, « Should, day 2 »
- **Base :** `main@1091581`, branche `issue-88-morning-audio-briefing`
- **Modules touchés :** `proc_or`, `proc_drafts`, `proc_contracts`, `voice`, `proc_assistant`, `app/worker.py`
- **Date :** 2026-11-28

## Contexte

Chaque matin, le Directeur Général reçoit un point court : les nouvelles alertes du jour, les lots devenus
critiques depuis la veille, le lot le plus exposé et ce qui pourrait le sauver. Le texte est écrit par du code à
partir des alertes stockées (`proc_contracts`) et des risques (`proc_or`) ; aucun modèle ne produit, n'arrondit ni
ne reformule un chiffre. Le texte est ensuite prononcé par le module `voice`, puis livré sur Telegram au rôle
`director_general`.

## Décisions

| # | Décision | Pourquoi | Alternative écartée |
|---|---|---|---|
| D1 | Le texte parlé va au TTS à `level="internal"`. Il est construit par code sur une liste blanche : libellés de lot (« AO 11, lot 2 »), comptes, affichages de risque, dates parlées, nombres de jours, niveaux d'alerte et `SaveAction.description`. Jamais de montant, de nom de soumissionnaire, d'offre, d'estimation ni de contenu d'évaluation. | Les deux modèles TTS ne sont déclarés que pour `internal` (`inference/registry.yaml`). À `confidential`, l'appel est toujours `PolicyBlocked`. **Un humain (propriétaire du dépôt) doit approuver D1 ; la PR l'indique en gras et ne fusionne pas sans cet accord.** | Garder `confidential` : plus aucune parole possible. TTS local : aucun modèle local n'existe. |
| D2 | Aucun LLM. Un gabarit français écrit les phrases ; `grounding_problems` vérifie le résultat dans les tests. | Règle d'or 1. Un prompt confidentiel ne peut aller qu'à `ollama.chat`, et sa sortie atteindrait ensuite un TTS externe. Un gabarit est déterministe et testable. | Réécriture locale Ollama derrière un drapeau : plus tard. |
| D3 | « Devenu rouge » = « devenu critique », avec la règle de synthèse (`risk is not None and (risk >= 0.5 or "expired" in flags)`). Calcul par recalcul des risques de la veille sur `snapshot_as_of(lots, hier)` avec la même graine. | Aucun état « rouge » n'existe et aucun historique de risque n'est stocké. Même seuil que la synthèse DG et le test de parité. | Table de snapshots quotidienne : plus auditable, mais migration et aucun historique au premier jour. Issue de suivi. |
| D4 | La règle critique devient publique dans `proc_or/contract.py` (`CRITICAL_THRESHOLD`, `is_critical`, `rank_critical`). `proc_drafts/synthesis.py` l'appelle sans changement de comportement. | Une seule définition partagée par la synthèse et le briefing. | La réécrire dans `proc_assistant` : copie d'une règle. |
| D5 | « Nouvelles alertes » = les lignes d'historique système du jour `raised` / `level_changed`, exposées par `proc_contracts.alerts_changed_on(as_of)` ; `notify` réutilise le même helper. | `status="new"` signifie « non acquittée » et répéterait de vieilles alertes chaque matin. | Filtrer sur `status="new"`. |
| D6 | Livraison = Telegram au rôle `director_general`. Le WAV part en `sendDocument` avec pour légende le texte du briefing. Si le TTS est refusé ou indisponible, le texte seul part en `sendMessage`. Pas de lecture audio sur le tableau de bord en v1. | Telegram porte déjà les textes d'alerte (#47). `sendVoice` exige OGG/Opus et `sendAudio` MP3/M4A : aucun transcodeur dans la pile. `voice` ne conserve aucun audio par conception. | `sendVoice` + ffmpeg (nouvelle dépendance système) ; lecture tableau de bord (stockage, rétention, contrôle d'accès). |
| D7 | La tâche tourne après la synchronisation des alertes, enfilée à la fin de `daily_alerts` (`morning_briefing.delay(report.as_of)`), pas comme entrée beat séparée. | Garantit la lecture de la synchronisation du jour, même lente. Ne peut jamais tourner avant 07:00 ni en UTC. | Entrée beat à 07:15 : plus simple, mais course avec une synchronisation lente. |
| D8 | Français seulement en v1, comme les textes Telegram d'alerte. | Le canal DG est en français aujourd'hui. | Voix arabe : suivi (qualité de vie). |

Budget (constantes du code, testées aux bornes) :

- `MAX_CHARS = 900`, `CHARS_PER_SECOND = 15`, `est_seconds = ceil(len(text) / 15)`.
- Audio accepté si `45_000 <= duration_ms <= 75_000`.
- Au plus `MAX_NAMED = 3` alertes et 3 lots devenus critiques sont nommés. Le reste est seulement compté
  (« et 2 autres »).

## Gabarit du texte (français, écrit par le code)

1. « Bonjour. Point des marchés du {date parlée}. »
2. Alertes : 0 → « Pas de nouvelle alerte ce matin. » ; sinon « {n} nouvelle(s) alerte(s) ce matin, dont {k}
   urgente(s) : » puis jusqu'à 3 éléments « {lot}, {jalon}, {échéance parlée}, {délai parlé} » et « et {r}
   autre(s) ».
3. Lots devenus critiques : 0 → « Pas de lot devenu critique depuis hier. » ; sinon jusqu'à 3 éléments
   « {lot}, risque {affichage} » ou « {lot}, offre expirée », puis « et {r} autres ».
4. Pire lot : « Le lot le plus exposé est {lot} : risque {affichage}, J120 le {date parlée}, {délai parlé}. »
5. Sauvetage selon `SaveStatus` : `saved` → « Pour le sauver, recommandation simulée : {actions}. » ;
   `cannot_save` → « Les leviers du modèle ne le sauvent pas ; recommandation à confirmer : {alternatives}. » ;
   phrases fixes pour `expired`, `missing_dates`, `already_safe`, `not_open`.
6. Toujours en dernier (BF18) : « Information interne, elle ne décide de rien : les décisions restent à valider. »

Si le calcul des risques échoue : « Risques non calculés ce matin. » et aucun chiffre inventé. Si seul
`save_tender` échoue : « Recommandation non calculée ce matin. »

Les mots « aucun / aucune / plusieurs / chaque / tout » sont évités : le contrôle d'ancrage les rejette comme
quantificateurs vagues, et le texte doit passer ce contrôle.

## Unités

- **U0** : ce fichier de plan.
- **U1** `proc_or` : `critical.py` (`CRITICAL_THRESHOLD`, `is_critical`, `rank_critical`, `lot_sort_key`) exposé
  par `contract.py`, tests aux bornes 0,4999 / 0,5, drapeau `expired`, tri.
- **U2** `proc_drafts` : la synthèse lit la règle de `proc_or` ; `CRITICAL_THRESHOLD` reste un alias ; test
  d'identité.
- **U3** `proc_contracts` : `AlertChange`, `alerts_changed_on(as_of)` ; `notify._trigger` délègue au même helper.
- **U4** `proc_contracts` : `TelegramNotifier.send_document` (multipart, légende ≤ 1024), port `FileSender`,
  `BriefingDelivery`, `send_briefing` (audio → document, sinon message).
- **U5** `voice` : `wav_duration_ms` dans le contrat.
- **U6** `proc_assistant` : `morning_briefing.py` (faits + gabarit pur), modèles et entrées dans `contract.py`,
  tests texte, budget, dates parlées, gardes, bascule critique, nouvelles alertes, intégration.
- **U7** `proc_assistant` : `speak_morning_briefing`, `run_morning_briefing`, rapport sans texte ni audio.
- **U8** `app/worker.py` : tâche `proc_assistant.morning_briefing`, enfilage dans `daily_alerts`.
- **U9** documentation (`proc_assistant/README.md`, `.env.example`).

## Ce que les règles d'or interdisent ici

- Aucun appel LLM dans le briefing ; aucun chiffre produit hors du code.
- Aucun montant, nom de soumissionnaire, offre, rapport d'évaluation, CIN/RNE/téléphone, suite de 8 chiffres.
- Aucun `level=None` ni `confidential` au TTS ; ne pas élargir la clearance dans `registry.yaml`.
- Aucune action : pas d'attribution, approbation, signature, notification à un soumissionnaire ni paiement. Le
  briefing ne va qu'à un rôle interne et finit toujours par la phrase BF18 ; les pistes sont « recommandation »
  et « simulé ».
- Ni l'audio ni le texte ne sont stockés en base, dans le résultat Celery ou dans les journaux.
- Aucun jeton ni identifiant de chat dans le dépôt. `data/rassed/raw/` intouché.

## Risques connus

- Bruit Monte Carlo autour de 0,5 : un lot à 0,50/0,49 peut basculer un matin sur deux. Même graine les deux
  jours ; la table de snapshots (suivi) corrigera.
- Date des lignes d'historique comparée en UTC comme `notify` ; une synchronisation manuelle après 23:00 UTC
  compterait la veille (même comportement que le notifieur).
- Changement de fournisseur TTS : taux d'échantillonnage différent → `wav_duration_ms` lève, seul le texte part.
- Une description de sauvegarde qui contiendrait un montant ferait échouer le test de garde : voulu.

## Plan de recette (avant staging)

1. `docker compose up`, données réelles, `celery -A app.worker call proc_contracts.daily_alerts` ; le journal
   montre `proc_assistant.morning_briefing` avec `chars ≤ 900`, `audio="spoken"`, `duration_ok=true`.
2. Chat Telegram de staging lié à `director_general` : écouter le WAV, 45–75 s ; comparer la légende à
   `/insights` et à la synthèse DG (même pire lot, même affichage de risque, même J120).
3. Retirer `director_general` de `TELEGRAM_CHAT_IDS` : la tâche réussit avec
   `delivery.failed={"director_general": "no_chat_for_role"}`.
4. Sans clés TTS : le texte seul arrive, `audio="no_voice"` ou `"failed"`.
5. Jour sans changement d'alerte : « Pas de nouvelle alerte ce matin. »
6. Inspecter Redis et les journaux : aucun libellé de lot, aucun octet audio, aucun jeton.
