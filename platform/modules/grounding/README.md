# grounding

Vérifie qu'un texte rédigé par un modèle ne contient que des faits fournis par le code.

## Points d'entrée

- `contract.grounding_problems(text, facts)` : vérifie un texte contre une liste de faits (reprise du contrôle du briefing).
- `contract.source_problems(text, sources)` : vérifie un texte contre des **champs sources** (texte brut) et renvoie la
  liste triée des problèmes ; vide = fondé. Utilisé par la veille pour garder ou jeter un résumé écrit par un modèle.
  `contract.SOURCE_PROBLEM_KINDS` liste les natures possibles.

### Règles de `source_problems`

Le texte est normalisé (NFC), découpé en morceaux, et chaque morceau porteur d'un fait devient un fait avec un
**rôle** et un affichage exact. Un fait du texte n'est accepté que si le même couple (rôle, affichage) a été extrait
d'un des champs sources, pris séparément. Rôles :

- `link` : lien ou adresse (`://`, `www.`, `@`, forme de domaine). Jamais accepté, même s'il figure dans la source
  (`link_in_text`).
- `date` : date numérique (3 nombres séparés par `/`, `-` ou `.`), mois (français, anglais, arabe maghrébin et
  mashriqi, arabizi), éventuellement précédé du jour et suivi de l'année (« 3 mars 2026 »), jours de la semaine et
  mots relatifs (hier, demain, avant, après, aujourd'hui, اليوم...) (`unsourced_date`).
- `article` : mot-clé d'article (article, art, alinéa, فصل, مادة...) fusionné avec son numéro, avec ou sans « n° »,
  élision comprise (« L'article 30 ») (`unsourced_article`).
- `number` : tout autre morceau portant un chiffre ; le signe `+`, `−` ou le tiret qui précède le chiffre fait partie
  du fait (`unsourced_number`). Une unité juste après, ou un mot de signe juste avant, est refusé.

S'y ajoutent : tout nombre écrit en toutes lettres est refusé, même présent dans la source et même quand le mot est
aussi un mois ou un jour (« sept », الأحد) ; les chiffres, caractères invisibles et signes de pourcentage hors des
faits sont refusés comme dans le contrôle du briefing. Le contrôle préfère sur-refuser.

## Nature du module

Pur : aucun modèle appelé, aucun état, aucune table. Le schéma `grounding` n'existe que pour la règle d'une racine de migration par module.

## Tests

Depuis `platform/` :

```
pytest -rs modules/grounding
```
