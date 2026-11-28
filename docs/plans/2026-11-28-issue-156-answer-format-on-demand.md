# Issue #156: Rassed — Format de réponse sur demande (court, détaillé, tableau)

**Date:** 2026-11-28  
**Status:** ✅ Completed  
**Branch:** `feat/issue-156-answer-format-on-request`  
**Base commit:** `8fb80af` (main)

---

## Contexte

L'agent Rassed répond aux questions des utilisateurs par une réponse établie par le code (facts du tool). Cette réponse contient une liste d'éléments (marchés à risque, alertes, etc.). Jusqu'à présent, le format de cette liste était fixe : en-tête + résumé + une puce par élément.

L'objectif de cette issue est de permettre à l'utilisateur de demander un format de réponse spécifique via un mot-clé détecté dans sa question :
- **court** : résumé + 3 premiers éléments max + mention du total  
- **détaillé** : résumé + tous les éléments (comportement existant)  
- **tableau** : résumé + éléments sous forme de tableau avec en-têtes  

**Approche requise :** filtrage par mots-clés en code pur (pas de modèle), stockage du format dans l'état de conversation (sticky comme la langue).

---

## Architecture

### 1. Contrats (proc_conversation et proc_assistant)

**Fichier:** `platform/modules/proc_conversation/contract.py`

Ajout du type et des champs :
```python
FormatRef = Literal["short", "detailed", "table"]

@dataclass
class Cues:
    format: FormatRef | None = None      # Détecté de la question

@dataclass
class ConversationState:
    format: FormatRef | None = None      # Format sticky
```

**Fichier:** `platform/modules/proc_assistant/contract.py`

```python
@dataclass
class BriefingRequest:
    format: FormatRef | None = None      # Format résolu (request > cues > state)

@dataclass
class BriefingReply:
    format: FormatRef | None = None      # Format utilisé pour cette réponse
```

### 2. Détection des mots-clés (cues.py)

**Fichier:** `platform/modules/proc_conversation/cues.py`

Lexique `_FORMAT_PATTERNS` avec 3 ensembles de mots-clés (FR/AR/EN/AEB) :
- **Short** : "résumé", "en bref", "synthèse courte", "version courte", "court", "short", "briefly", "in brief", "in a nutshell", "summarize", "باختصار", "الخلاصة فقط"
- **Detailed** : "en détail", "détaillé", "explique-moi", "avec détails", "detailed", "in detail", "explain", "more details", "بالتفصيل", "اشرح"
- **Table** : "tableau", "sous forme de tableau", "sous forme d'un tableau", "table", "as a table", "in a table", "tabular", "جدول", "في شكل جدول"

Stratégie : **le dernier mot-clé par position gagne** (permet à l'utilisateur de corriger : "résumé... non, tableau").

Intégration dans `read_cues()` :
```python
fmt: str | None = None
fmt_best = -1
for fmt_name, pattern in _FORMAT_PATTERNS:
    for found in pattern.finditer(text):
        if found.start() > fmt_best:
            fmt_best, fmt = found.start(), fmt_name
```

### 3. Propagation du format (resolution.py)

**Fichier:** `platform/modules/proc_conversation/resolution.py`

Comme la langue, le format est **sticky** dans la ConversationState :
```python
fmt = named.format or cues.format
if fmt is None and state.format:
    fmt = state.format
```

Le format est ensuite persisté et reporté dans le reply.

### 4. Rendu des réponses (code_answer.py)

**Fichier:** `platform/modules/proc_assistant/code_answer.py`

Nouvelle fonction `render(output, language, header_key, fmt=None)` supportant 3 niveaux :

#### **Short (court)**
- Montre `SHORT_MAX_ITEMS` (3) premiers éléments max
- Ajoute une note : "Résumé des 3 premiers éléments sur 10."
- Utilise les mêmes puce que le format standard

#### **Detailed (détaillé)**
- Montre tous les éléments comme puce (comportement existant)
- Équivalent au format standard

#### **Table (tableau)**
- Génère un bloc `§TABLE§` (marqueur pour la couche web)
- Format : `§TABLE§\nheader\trow1col1\trow1col2\n...\nrowNcol1\trowNcol2`
- Fallback au format standard si pas d'éléments (cas d'une seule fact comme "portfolio")
- Parsing interne : scinde `label : fact1, fact2` en colonnes (helper `_split_item`)

#### **None (défaut)**
- Comportement existant : tous les éléments en puce

Textes multilingues (FR/AR/EN) pour le label court-truncated :
```python
"short_truncated": {
    "fr": "Résumé des {n} premiers éléments sur {total}.",
    "ar": "ملخص أوّل {n} عناصر من أصل {total}.",
    "en": "Summary of the first {n} items out of {total}.",
}
```

### 5. Injection du format (service.py et memory.py)

**Fichier:** `platform/modules/proc_assistant/service.py`

Les fonctions `_no_model_reply()`, `_code_reply()` et `_ask()` acceptent le paramètre `fmt` et le propagent à `code_answer.render()`.

**Fichier:** `platform/modules/proc_assistant/memory.py`

La classe `Named` reçoit le format, qui est résolu en cascade :
1. Format de la requête (`request.format`)
2. Format des cues (`cues.format`)
3. Format de l'état (`state.format`)

Le format résolu est :
- Injecté dans la requête effective (`model_copy(update={"format": fmt})`)
- Persisté dans la ConversationState
- Reporté dans le reply (`reply.model_copy(update={"format": reply.format or fmt})`)

### 6. Couche web (briefing.ts et briefing-reply.tsx)

**Fichier:** `web/lib/briefing.ts`

Type `Block` enrichi :
```typescript
interface Block {
  type: "paragraph" | "item" | "table";
  text: string;
  rows?: string[][]; // Pour les blocs table
}
```

La fonction `toBlocks()` parse les marqueurs `§TABLE§` :
- Détecte le marqueur au début d'une ligne
- Collecte les lignes suivantes (tab-séparées) jusqu'à une ligne vide ou fin
- Parse les colonnes (split par `\t`)

**Fichier:** `web/components/rassed/briefing-reply.tsx`

Rendu des blocs table en HTML `<table>` :
```tsx
<table className="briefing-table">
  <thead><tr><th>...</th></tr></thead>
  <tbody><tr><td>...</td></tr></tbody>
</table>
```

---

## Validation et conformité

### Sécurité (Grounding)

✅ La validation des faits (`grounding_problems()`) reste appliquée dans tous les formats.  
- Le format **ne change pas les faits** : il contrôle seulement le nombre d'éléments affichés ou la mise en forme.
- Les faits rejetés (avec digits ou mentions de modèle) sont toujours rejetés en toutes formats.

### Tests

#### Python (proc_conversation et proc_assistant)
- **test_format_cues.py** : 13 tests
  - Détection multilingue (FR/AR/EN/AEB)
  - Priorité au dernier mot-clé
  - Pas d'interférence avec la détection de nombres
- **test_code_answer_formats.py** : 28 tests
  - Parsing des items (`_split_item`, `_item_to_row`)
  - Construction de tableau (`_build_table`)
  - Rendu de chaque format (short/detailed/table)
  - Fallback tableau→standard si pas d'éléments
  - Multilingue (FR/AR/EN)
- **test_code_answer.py** et **test_service.py** : updates pour gérer le nouveau texte de template

**Total Python :** 408 tests ✅ tous passent

#### TypeScript (web)
- **briefing.test.ts** : 6 tests table
  - Parsing du marqueur `§TABLE§`
  - Arrêt à la ligne vide
  - Contenu mixte (table + bullets)
- **briefing-reply.test.tsx** : 5 tests table
  - Rendu HTML table
  - En-têtes et lignes correctes
  - `data-testid` pour testing
  - Contenu mixte

**Total TypeScript :** 34 tests ✅ tous passent

---

## Décisions de conception

### 1. Format court : limite fixe vs. adaptive
✅ **Limite fixe (SHORT_MAX_ITEMS=3)** — simple, prévisible, aligné avec l'exemple d'usage initial.  
❌ Estimation ML de verbosité — rejetée pour complexité et incertitude.

### 2. Détection : keywords vs. modèle
✅ **Lexique en code** — efficace, déterministe, correspond à "Le plus efficace est un filtre de périmètre écrit en code".  
❌ Routing via modèle — rejeté (latence, coût, complexité).

### 3. Format sticky : persistent vs. session-only
✅ **Persistent dans ConversationState** — comme la langue, permet "maintenant en version courte" pour re-rendre le même sujet.  
❌ Session-only — rejeté (perte de contexte entre requêtes).

### 4. Table : marqueur vs. HTML
✅ **§TABLE§ marker** — permet à la couche web de détecter et styler, agnostique du rendu final.  
❌ HTML `<table>` embarqué — rejeté (mélange de couches, pas flexibilité pour CLI/chat).

### 5. Dernière correspondance : first-wins vs. last-wins
✅ **Last-wins (par position)** — permet correction utilisateur ("résumé... non tableau").  
❌ First-wins — rejeté (pas d'override possible).

---

## Commits et déploiement

### Fichiers modifiés
- `platform/modules/proc_conversation/contract.py` — +FormatRef, Cues.format, ConversationState.format, Named.format
- `platform/modules/proc_conversation/cues.py` — +_FORMAT_PATTERNS, format detection loop
- `platform/modules/proc_conversation/resolution.py` — format sticky resolution
- `platform/modules/proc_conversation/tests/test_format_cues.py` — 13 tests ✅ NEW
- `platform/modules/proc_assistant/contract.py` — +BriefingRequest.format, BriefingReply.format
- `platform/modules/proc_assistant/code_answer.py` — render() with fmt support, _build_table, TABLE_MARKER
- `platform/modules/proc_assistant/service.py` — fmt param in _no_model_reply, _code_reply, _ask
- `platform/modules/proc_assistant/memory.py` — Named.format resolution + persistence
- `platform/modules/proc_assistant/tests/test_code_answer_formats.py` — 28 tests ✅ NEW
- `platform/modules/proc_assistant/tests/test_code_answer.py` — +6 updated for short_truncated
- `platform/modules/proc_assistant/tests/test_service.py` — +1 updated for grounding skip
- `web/lib/briefing.ts` — Block.type += "table", toBlocks table parsing
- `web/components/rassed/briefing-reply.tsx` — table HTML rendering
- `web/tests/briefing.test.ts` — +6 tests table ✅ ADDED
- `web/tests/briefing-reply.test.tsx` — +5 tests table ✅ ADDED

### Commande de merge
```bash
git add .
git commit -m "feat(rassed): answer format on demand—short/detailed/table (#156)"
git push origin feat/issue-156-answer-format-on-request
```

---

## Prochaines étapes possibles

- [ ] CSS pour `.briefing-table` (alternating rows, borders, mobile responsiveness)
- [ ] Export table en CSV/Excel depuis le briefing
- [ ] Format personnalisé par rôle (ex: finance=table, DG=court)
- [ ] Template de colonnes prédéfinis (assets, risks, timeline)
- [ ] Compression de tableau : "Show 5 of 42 rows" avec pagination

---

## Références

- **Issue GitHub:** #156  
- **Dépendances:**  
  - ✅ #155 (proc_conversation refactor) — merged  
  - ✅ #157 (web briefing types) — merged  
- **Liens sectoriels:**  
  - proc_conversation: question → cues → format sticky  
  - proc_assistant: facts → code_answer render + format  
  - web: table rendering + toBlocks parsing  
  - grounding: validation inchangée (tous formats)
