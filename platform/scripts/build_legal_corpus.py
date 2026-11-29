"""Build proc_legal source YAML files from the downloaded originals.

Only mechanical cleanups, never rewording:
- NFKC (Arabic presentation forms -> standard letters), tatweel removed;
- mirrored brackets from RTL extraction ")6 (" -> "(6)";
- journal page headers/footers dropped;
- a missing space in "الفصل9" restored so the heading is recognised.
Usage: python -I build_corpus.py <extract_dir> <corpus_dir>
"""
import re
import sys
import unicodedata
from pathlib import Path

import yaml

src, out = Path(sys.argv[1]), Path(sys.argv[2])


def dump(path: Path, meta: dict, body: str | None = None, articles: list | None = None) -> None:
    doc = dict(meta)
    if body is not None:
        doc["body"] = body
    else:
        doc["articles"] = articles
    path.write_text(yaml.safe_dump(doc, allow_unicode=True, sort_keys=False, width=10_000), encoding="utf-8")
    print("wrote", path)


# ---- decree 2014-1039 (Arabic, JORT n° 22 of 18 March 2014) --------------------------
t = unicodedata.normalize("NFKC", (src / "decret_2014_1039_ar.txt").read_text(encoding="utf-8"))
lines = t.split("\n")
start = next(i for i, l in enumerate(lines) if "1039" in l and "أمر" in l)
end = next(i for i, l in enumerate(lines) if i > start and l.strip().startswith("تونس في 13"))
kept = []
for line in lines[start:end + 1]:
    if "الرائد الرسمي للجمهورية التونسية" in line or line.strip() == "\f":
        continue
    line = line.replace("\f", "").strip()
    line = re.sub(r"(ال)ف+ـ*ـ*\s*(?=صل)", r"\1ف", line)  # "الفــصل" -> "الفصل"
    line = re.sub(r"^(الفصل)(\d)", r"\1 \2", line)
    # heading separator: "الفصل 2 ـ" / "الفصل 2 -" -> "الفصل 2 - "
    line = re.sub(r"^(الفصل\s+(?:\d+|الأول))\s*[ـ\-–]+\s*", r"\1 - ", line)
    line = line.replace("ـ", "")  # remaining tatweel (kashida) inside words
    line = re.sub(r"\)\s*([^()]{1,40}?)\s*\(", r"(\1)", line)  # mirrored brackets
    if re.match(r"^الفصل\s+\d+\s+(?![-])", line) and kept:  # wrapped cross-reference
        kept[-1] = kept[-1] + " " + line
        continue
    kept.append(line)
dump(out / "decree" / "decret_2014_1039_ar.yaml", {
    "text_id": "decret-2014-1039",
    "title": "أمر عدد 1039 لسنة 2014 مؤرخ في 13 مارس 2014 يتعلق بتنظيم الصفقات العمومية",
    "rank": "decree", "label": "legal", "version": "2014-03-13",
    "effective_date": "2014-03-13", "published": "2014-03-18", "language": "ar",
    "source_url": "https://lp.gov.lb/backoffice//uploads/files/تونس - أمر عدد 1039 لسنة 2014 يتعلق بتنظيم الصفقات العمومية.pdf",
    "fictitious": False,
}, body="\n".join(kept))

# ---- ONMP-style SME access guide (French, December 2016) ----------------------------
g = unicodedata.normalize("NFKC", (src / "guide_acces_marches_publics_fr.txt").read_text(encoding="utf-8"))
glines = [l.replace("\f", "") for l in g.split("\n")]
head_re = re.compile(r"^ ?(\d{1,2}\.\d{1,2}) ?[-–]\s*(.*)$")
articles, cur = [], None
for line in glines:
    m = head_re.match(line)
    if m:
        cur = {"key": m.group(1), "heading": f"Section {m.group(1)} — {m.group(2).strip()}", "lines": []}
        articles.append(cur)
        continue
    if cur is not None:
        cur["lines"].append(line.rstrip())
items = []
for a in articles:
    text = re.sub(r"-\n(?=[a-zà-ÿ])", "", "\n".join(a["lines"])).strip()  # join hyphenated breaks
    text = re.sub(r"\n{3,}", "\n\n", text)
    if text:
        items.append({"key": a["key"], "heading": a["heading"], "text": text})
dump(out / "guide" / "guide_acces_pme_marches_publics_fr.yaml", {
    "text_id": "guide-acces-pme-marches-publics",
    "title": "Guide d’accès des PME aux marchés publics (décembre 2016)",
    "rank": "guide", "label": "recommendation", "version": "2016-12",
    "effective_date": "2016-12-01", "published": None, "language": "fr",
    "source_url": "https://www.ccibizerte.org/tiny_mce/plugins/filemanager/files/Guide-dacces-aux-marches-publics-Version-Francaise.pdf",
    "fictitious": False,
}, articles=items)

# ---- AFI internal note on late penalties (Arabic) ------------------------------------
n = unicodedata.normalize("NFKC", (src / "note_penalites_afi_ar.txt").read_text(encoding="utf-8")).strip()
dump(out / "afi" / "note_penalites_afi_ar.yaml", {
    "text_id": "afi-note-penalites-retard",
    "title": "مذكرة الوكالة العقارية الصناعية: غرامات التأخير",
    "rank": "circular", "label": "recommendation", "version": "2026",
    "effective_date": "2026-01-01", "published": None, "language": "ar",
    "source_url": None, "fictitious": False,
}, articles=[{"key": "1", "heading": "غرامات التأخير", "text": n}])
