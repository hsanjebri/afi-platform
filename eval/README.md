# eval — jeux de test et métriques

Jeux d'évaluation et scripts de mesure, séparés des tests unitaires de `platform/`.

```
eval/
  rassed/   questions juridiques avec article attendu, scénarios J120, contrôles des calculs
  dalila/   jeux de Dalila
```

Règles : un jeu = un fichier versionné (JSONL ou YAML) + un script qui affiche ses métriques ;
aucune donnée confidentielle (offres, soumissionnaires, estimations, données personnelles).
