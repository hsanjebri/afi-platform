# grounding

Vérifie qu'un texte rédigé par un modèle ne contient que des faits fournis par le code.

## Points d'entrée

- `contract.grounding_problems(text, facts)` : vérifie un texte contre une liste de faits (reprise du contrôle du briefing).
- Le second point d'entrée, qui vérifie un texte contre un texte source, arrive avec U2.

## Nature du module

Pur : aucun modèle appelé, aucun état, aucune table. Le schéma `grounding` n'existe que pour la règle d'une racine de migration par module.

## Tests

Depuis `platform/` :

```
pytest -rs modules/grounding
```
