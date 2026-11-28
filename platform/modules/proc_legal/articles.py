
"""Article splitter and article-key normaliser. Pure functions: no I/O, no model, legal text is never altered."""
import re
import unicodedata

from modules.proc_legal.contract import ARTICLE_KEY_PATTERN, SourceArticle, SourceRefused

_KEY_RE = re.compile(ARTICLE_KEY_PATTERN)
_REMOVED = {"ـ"} | {chr(c) for c in range(0x064B, 0x0660)} | {"ٰ"}  # tatweel, harakat

_SUFFIXES = (
    "bis|ter|quater|quinquies|sexies|septies|octies|nonies|decies"
    "|undecies|duodecies|tredecies|quaterdecies|quindecies"
    "|sexdecies|septdecies|octodecies"
)

_AR_SUFFIXES = {
    "مكرر": "bis",
    "ثانيا": "bis",
    "ثالثا": "ter",
    "رابعا": "quater",
    "خامسا": "quinquies",
    "سادسا": "sexies",
    "سابعا": "septies",
    "ثامنا": "octies",
    "تاسعا": "nonies",
    "عاشرا": "decies",
    "حادي عشر": "undecies",
    "ثاني عشر": "duodecies",
    "ثالث عشر": "tredecies",
    "رابع عشر": "quaterdecies",
    "خامس عشر": "quindecies",
    "سادس عشر": "sexdecies",
    "سابع عشر": "septdecies",
    "ثامن عشر": "octodecies",
}

_AR_SUFFIX_PATTERN = "|".join(
    re.escape(suffix) for suffix in sorted(_AR_SUFFIXES, key=len, reverse=True)
)

_ORDINALS = ("premier", "1er", "الأول", "الاول")
_ABROGATED = ("abrogé", "ملغى")

_FR_HEADING = re.compile(
    rf"^(?P<head>(?:article\s+|art\.\s*)(?P<num>premier|1er|\d{{1,4}})(?:\s+(?P<suf>{_SUFFIXES}))?"
    rf"(?:\s*\((?P<mark>nouveau|nouvelle rédaction|ajouté|abrogé)\))?)\s*(?:$|[-–—.:](?:\s+(?P<rest>.*))?$)"
)

_AR_HEADING = re.compile(
    rf"^(?P<head>الفصل\s+(?P<num>الأول|الاول|\d{{1,4}})(?:\s+(?P<suf>{_AR_SUFFIX_PATTERN}))?"
    rf"(?:\s*\((?P<mark>جديد|جديدة|مضاف|ملغى)\))?)\s*(?:$|[-–—.:](?:\s+(?P<rest>.*))?$)"
)

# A line is a heading candidate when, once decoration and invisible characters are removed, it starts with the
# heading word and that word is not the start of a longer word. A candidate is either a clean heading or refused.
_FR_CANDIDATE = re.compile(r"^(?:article|art)(?![^\W\d_])")
_AR_CANDIDATE = re.compile(r"^الفصل(?![^\W\d_])")
_DECORATION = "*_#\"'`«»“”„‘’•·▪●◦‣>~|-–—−"
_PREFIX = re.compile(r"^(?:article|art\.|art|الفصل)\s*")
_GLUED = re.compile(r"^(\d+(?:\.\d+)*)(?=[a-z])")


def _fold_cluster(cluster: str, casefold: bool) -> str:
    out = []
    normalised = unicodedata.normalize("NFKC", cluster)
    for ch in (normalised.casefold() if casefold else normalised):
        if ch in _REMOVED:
            continue
        out.append(str(unicodedata.decimal(ch)) if unicodedata.category(ch) == "Nd" else ch)
    return "".join(out)


def _fold_with_map(line: str, casefold: bool = False) -> tuple[str, list[int]]:
    """The folded line and, for each folded character, the index in `line` where its source cluster starts."""
    clusters: list[tuple[int, str]] = []
    for i, ch in enumerate(line):
        if clusters and unicodedata.category(ch).startswith("M"):
            clusters[-1] = (clusters[-1][0], clusters[-1][1] + ch)
        else:
            clusters.append((i, ch))
    folded: list[str] = []
    mapping: list[int] = []
    for start, cluster in clusters:
        piece = _fold_cluster(cluster, casefold)
        folded.append(piece)
        mapping.extend([start] * len(piece))
    return "".join(folded), mapping


def fold_line(line: str) -> str:
    """NFKC, tatweel and harakat removed, every Unicode decimal digit mapped to ASCII. Used for detection only."""
    return _fold_with_map(line)[0]


def _candidate_text(line: str) -> str:
    """The folded line without invisible characters or leading whitespace and decoration. Detection only."""
    folded = fold_line(line).casefold()
    visible = "".join(ch for ch in folded if unicodedata.category(ch) != "Cf")
    return visible.lstrip().lstrip(_DECORATION + " \t\u00a0").lstrip()


def normalize_article_key(raw: str) -> str | None:
    """The single article-key normaliser; None when the result is not a canonical key."""
    if not isinstance(raw, str):
        return None

    text = fold_line(raw).casefold().strip()
    text = _PREFIX.sub("", text, count=1).strip()

    for arabic, latin in sorted(_AR_SUFFIXES.items(), key=lambda item: len(item[0]), reverse=True):
        if text.endswith(" " + arabic):
            text = text[: -(len(arabic))].rstrip() + " " + latin
            break
        if text == arabic:
            text = latin
            break

    tokens = []
    for token in text.split():
        if token in _ORDINALS:
            token = "1"
        tokens.append(token)

    text = " ".join(tokens)
    text = _GLUED.sub(r"\1 ", text)
    number, _, suffix = text.partition(" ")
    parts = number.split(".")

    if not all(p.isascii() and p.isdigit() for p in parts):
        return None

    first = parts[0].lstrip("0")
    if not first:
        return None

    parts = [first] + [p.lstrip("0") or "0" for p in parts[1:]]
    key = ".".join(parts) + (f" {suffix.strip()}" if suffix.strip() else "")
    return key if _KEY_RE.fullmatch(key) else None


def split_articles(body: str, language: str) -> tuple[list[SourceArticle], int]:
    """Split a plain-text body by article headings; returns the articles and the preamble character count."""
    heading_re, candidate_re = (
        (_AR_HEADING, _AR_CANDIDATE) if language == "ar" else (_FR_HEADING, _FR_CANDIDATE)
    )
    lines = body.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    preamble: list[str] = []
    current: dict | None = None
    found: list[dict] = []

    for number, line in enumerate(lines, start=1):
        folded, mapping = _fold_with_map(line, casefold=True)
        match = heading_re.match(folded)

        if not match:
            if candidate_re.match(_candidate_text(line)):
                raise SourceRefused("ambiguous_heading", line=number)
            (current["lines"] if current else preamble).append(line)
            continue

        def original_index(folded_index: int) -> int:
            return mapping[folded_index] if folded_index < len(mapping) else len(line)

        suffix = match.group("suf")
        suffix = _AR_SUFFIXES.get(suffix, suffix) if suffix else None
        num = "1" if match.group("num") in _ORDINALS else match.group("num")
        key = normalize_article_key(f"{num} {suffix}" if suffix else num)

        if key is None:
            raise SourceRefused("ambiguous_heading", line=number)

        head_end = original_index(match.end("head"))
        rest_text = line[original_index(match.start("rest")):] if match.group("rest") else ""

        current = {
            "key": key,
            "heading": line[:head_end].rstrip(),
            "lines": [rest_text],
            "line": number,
            "abrogated": match.group("mark") in _ABROGATED,
        }
        found.append(current)

    if not found:
        raise SourceRefused("no_article")

    articles: list[SourceArticle] = []
    seen: set[str] = set()

    for item in found:
        if item["key"] in seen:
            raise SourceRefused("duplicate_article", line=item["line"], key=item["key"])
        seen.add(item["key"])

        text = "\n".join(item["lines"]).strip()
        if not text and not item["abrogated"]:
            raise SourceRefused("empty_article", line=item["line"], key=item["key"])

        articles.append(SourceArticle(key=item["key"], heading=item["heading"], text=text))

    return articles, len("\n".join(preamble).strip())
