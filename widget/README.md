# widget — widget Dalila intégrable

Le widget est un script unique (`web/public/widget.js`, servi par l'application web) qui ajoute
l'assistant Dalila à une page tierce. Il consomme l'API de `platform/` ; aucune logique métier ici.

## Intégration

```html
<script src="https://<hôte-web>/widget.js"
        data-api="https://<hôte-api>"
        data-key="dlw_..."
        data-lang="fr"
        data-zone="12"
        defer></script>
```

- `data-api` (obligatoire) : adresse de l'API.
- `data-key` (obligatoire) : clé de site. C'est une clé publique de site, pas un secret ; elle n'est
  utile que depuis les origines autorisées.
- `data-lang` (facultatif) : `fr`, `ar` ou `en` (par défaut `fr`).
- `data-zone` (facultatif) : identifiant de zone par défaut.

Sans `data-key` ou `data-api`, rien n'est affiché (un avertissement est écrit dans la console).

## Contexte de la page : `Dalila.setContext`

```js
Dalila.setContext({ zone: 12, lot: 345, language: "ar" });
```

Les trois champs sont facultatifs ; `zone` et `lot` acceptent `null` pour effacer. `Dalila.getContext()`
renvoie le contexte courant. Le texte affiché passe toujours par `textContent`.

## Clés et origines

Un administrateur émet une clé liée à une origine :

```
python -m modules.dalila_widget issue --site <site> --origin http://localhost:8080 --by <admin>
```

La clé n'est stockée que hachée et n'est montrée qu'une fois. L'API refuse toute requête dont
l'origine n'est pas celle déclarée pour la clé. L'ancienne route de compatibilité exige aussi une clé,
sauf si un administrateur marque l'ancien site d'AFI `legacy_origin_only`.

## Page de test hostile

```
python3 -m http.server 8080 -d widget/test-page
```

Ouvrir `http://localhost:8080`, avec le web sur `localhost:3000` et l'API sur `localhost:8000`, après
avoir remplacé `REPLACE_WITH_ISSUED_KEY` par une clé émise pour l'origine `http://localhost:8080`
(ne jamais committer cette clé). À vérifier à l'oeil :

- le lanceur apparaît et reste lisible malgré les règles sur `*`, `div`, `button`, `input` et `:root` ;
- l'élément `dalila-widget` n'est pas masqué par la règle de la page ;
- les boutons de langue changent la langue ; en arabe, le panneau passe en RTL ;
- les éléments de la page portant les classes `dw-*` ne changent pas l'apparence du widget ;
- une réponse affiche ses sources et ses questions de suite.

## Limite de la protection CSS

Le widget vit dans un shadow DOM fermé et rétablit les propriétés de son élément hôte si la page les
modifie. Cela protège des règles CSS accidentelles de la page, pas d'une page hôte hostile : elle peut
retirer l'élément ou utiliser une règle `@layer` avec `!important`. Le widget ne doit donc jamais
porter de secret ni d'action sensible.
