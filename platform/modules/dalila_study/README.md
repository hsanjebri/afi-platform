# dalila_study

Étude de projet téléchargeable (PDF) d'un lot ou d'une zone industrielle, en français, arabe (de droite à gauche, lettres liées) ou anglais. Elle est composée par du code uniquement, à partir des contrats `dalila_tools` et `dalila_data` : aucun modèle de langage n'écrit quoi que ce soit. Une fonction de contrat (`study_pdf`), une route publique (`GET /dalila/study`), aucune table (`SCHEMA = None`).

## Règles

1. Nombres issus du code : chaque nombre du PDF est un champ d'un résultat des outils ou sa mise en forme déterministe ; aucun import de modèle.
2. Seuls les noms de zone et les numéros de lot sont copiés des données, après le filtre de publication (analyse `guards` + aucune suite de 6 chiffres ou plus) ; sinon la valeur est remplacée par son code avec la mention « nom masqué ». Si `guards` est indisponible, l'étude est refusée.
3. Langue : tous les titres et phrases viennent de la table de libellés ; `fr` et `en` ne contiennent aucune lettre arabe ; chiffres occidentaux partout.
4. Bidi : une seule primitive de ligne (`textline.py`) ; les segments sont dessinés dans l'ordre logique à leur position visuelle, le texte extrait garde donc l'ordre logique.
5. Déterminisme : métadonnées fixes, ordres fixes, bibliothèques et police épinglées, empreinte sha256 de référence (golden) par langue.
6. Une seule version des données : même `run_id` et même `content_digest` pour tous les résultats, sinon `data_changed` ; aucun import : `not_imported`.
7. « simulé » : pied de page si les données sont synthétiques ; section classement si données synthétiques ou pondérations à confirmer.
8. Incitations : si le catalogue est vide, une phrase le dit ; les entrées `to_confirm` portent « à confirmer ».
9. Introuvable : sujet absent, masqué, retenu ou de zone inconnue donnent les mêmes lectures, dans le même ordre, sans appel d'outil, et une seule erreur `StudyNotFound` (404).

Jamais imprimés : prix, noms de services, d'installations ou de documents, codes bruts, citations de lignes, identifiants d'import.

## Bibliothèques (versions exactes)

- `fpdf2==2.9.0` : écriture du PDF, Python pur.
- `uharfbuzz==0.57.0` : mise en forme (shaping) de l'arabe ; roues manylinux, aucun paquet système.
- `fonttools==4.68.0` : sous-ensemble de la police intégrée ; épinglée car elle décide des octets du PDF.

WeasyPrint (Pango, cairo) a été écarté : ces bibliothèques système ne sont pas dans l'image.

## Police

`fonts/DejaVuSans.ttf`, DejaVu Sans 2.37 (graisse normale seulement : les titres se distinguent par la taille), sha256
`ae7b7855e115a5966d8b1b3f80f254ccc117ec86f9965e202ee2940453837280`, vérifié par un test. Licence Bitstream Vera et modifications dans le domaine public : `fonts/LICENSE-DejaVu.txt`.

## À faire relire

Les libellés arabes attendent la relecture d'un collègue arabophone.

## Risque résiduel accepté

Le filtre de publication ne peut pas détecter un nom de personne seul, sans identifiant (téléphone, CIN, RNE, email). Les noms de zone sont les désignations publiques des zones de l'AFI ; ce risque est accepté par le décideur et repris dans la description de la PR. Le filtre peut aussi masquer à tort un nom innocent contenant 6 chiffres ou plus : le nom est alors remplacé par le code de la zone.

## Contrôle golden

Depuis `platform/` :

    python -m modules.dalila_study.tests.golden

Il rend l'étude d'exemple fixe dans chaque langue et compare l'empreinte sha256 ; il tourne aussi dans pytest et dans l'image (étape de fumée), pour qu'une différence d'octets entre Docker et CI fasse échouer la construction.
