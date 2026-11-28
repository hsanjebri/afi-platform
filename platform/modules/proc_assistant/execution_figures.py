"""The figures of an execution question, read by code (#159): never by a model.

« Le marché est réalisé à 40 %, alors que 65 % du délai contractuel est écoulé » gives progress 40 and time 65.
Each percentage takes the class of the nearest keyword (time, payment or progress, in French, Arabic or English); a class
named twice with different values, or a percentage with no keyword, is left out and reported, so the tool asks
back instead of guessing. A sample contract reference (« S-05 ») is read too. Decimals keep one number (« 40,5 % »).
"""
import re
import unicodedata
from dataclasses import dataclass, field
from decimal import Decimal

_PCT = re.compile(
    r"(?<![\d.,])(\d{1,3}(?:[.,]\d{1,2})?)\s*"
    r"(?:%|٪|pour\s?cents?(?![^\W_])|pourcents?(?![^\W_])|per\s?cents?(?![^\W_])|percents?(?![^\W_])|pct(?![^\W_])|(?:[بف]ال|في\s+ال)(?:ماية|مية|مايه|ميه)(?![^\W_]))")
_REF = re.compile(r"(?<![^\W_])s\s?-?\s?(0[1-9]|[1-9]\d)(?![\d])")

_KEYWORDS: dict[str, re.Pattern] = {
    "time": re.compile(r"delai|duree|temps|ecoul|consomm|اجل|مده|مدة|الوقت|مضى|مضت|انقض|مستهلك|الزمن"
                      r"|\b(?:time|elapsed|duration|deadline|contractual period)\b|\bof the (?:time|deadline|contractual period)\b"),
    "financial": re.compile(r"paye|paie|decaiss|financ|regle|verse|مدفوع|دفع|صرف|مالي|خلاص"
                           r"|\b(?:paid|payments?|invoiced)\b"),
    "progress": re.compile(r"realis|avancement|execut|physique|achev|travaux|انجاز|منجز|انجز|تقدم|اشغال"
                           r"|\b(?:done|completed?|achieved|physical|work)\b|(?<!financial )\bprogress\b"),
}
_PRIORITY = ("time", "financial", "progress")  # on equal distance


def normalize(text: str) -> str:
    """Case folded, accents and Arabic diacritics removed, every decimal digit mapped to ASCII, ٫ to a dot."""
    out = []
    for ch in unicodedata.normalize("NFKD", text):
        if ch == "ـ" or unicodedata.category(ch) == "Mn":
            continue
        if ch == "٫":
            ch = "."
        elif unicodedata.category(ch) == "Nd":
            ch = str(unicodedata.decimal(ch))
        out.append(ch)
    return "".join(out).casefold()


@dataclass
class ExecutionFigures:
    progress: Decimal | None = None
    time: Decimal | None = None
    financial: Decimal | None = None
    ref: str | None = None
    unclassified: int = 0              # percentages with no keyword
    ambiguous: list[str] = field(default_factory=list)  # classes named twice with different values

    def context(self) -> dict[str, str]:
        """The agent context: strings, empty when absent (the tool reads them, the model never binds them)."""
        def s(v: Decimal | None) -> str:
            return "" if v is None else str(v)
        return {"exec_progress": s(self.progress), "exec_time": s(self.time), "exec_financial": s(self.financial),
                "exec_ref": self.ref or ""}


def _distance(a: tuple[int, int], b: tuple[int, int]) -> int:
    return max(0, b[0] - a[1], a[0] - b[1])


def read(question: str | None) -> ExecutionFigures:
    text = normalize(question or "")
    figures = ExecutionFigures()
    ref = _REF.search(text)
    if ref:
        figures.ref = f"S-{int(ref.group(1)):02d}"
    hits = {name: [m.span() for m in pattern.finditer(text)] for name, pattern in _KEYWORDS.items()}
    found: dict[str, set[Decimal]] = {}
    for m in _PCT.finditer(text):
        value = Decimal(m.group(1).replace(",", "."))
        best: tuple[int, int, str] | None = None
        for rank, name in enumerate(_PRIORITY):
            for span in hits[name]:
                d = _distance(m.span(), span)
                if best is None or (d, rank) < best[:2]:
                    best = (d, rank, name)
        if best is None:
            figures.unclassified += 1
            continue
        found.setdefault(best[2], set()).add(value)
    for name, values in found.items():
        if len(values) == 1:
            setattr(figures, name, next(iter(values)))
        else:
            figures.ambiguous.append(name)
    return figures
