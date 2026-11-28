"""Word lists of the quantity check: number words, vague quantifiers, counted nouns, units.

Every entry is stored normalised: Latin entries casefolded and without accents, Arabic entries through
`numerals.normalise_arabic` (no harakat, alef forms folded, `ة` written `ه`, hamza carriers folded). Bigrams are
two normalised words joined by one space. Arabic, Tunisian and Arabizi numbers are NOT listed word by word: they
are found by stem (`ARABIC_STEMS`, `ARABIZI_STEMS`).
"""

from typing import NamedTuple


class Stem(NamedTuple):
    stem: str
    mode: str  # "exact" or "contained"
    allow: tuple[str, ...] = ()  # prefixes of ordinary words that contain the stem


def _words(text: str) -> frozenset[str]:
    return frozenset(text.split())


NUMBER_WORDS_FR = _words(
    """zero deux trois quatre cinq six sept huit neuf dix onze douze treize quatorze quinze seize
    vingt trente quarante cinquante soixante septante huitante octante nonante vingts cent cents mille
    million millions milliard milliards
    premier premiers premiere premieres second seconds seconde secondes
    deuxieme deuxiemes troisieme troisiemes quatrieme quatriemes cinquieme cinquiemes sixieme sixiemes
    septieme septiemes huitieme huitiemes neuvieme neuviemes dixieme dixiemes vingtieme vingtiemes
    centieme centiemes millieme milliemes
    demi demie demis demies moitie moities tiers quart quarts double doubles triple triples quadruple quadruples
    dizaine dizaines douzaine douzaines quinzaine quinzaines vingtaine vingtaines trentaine trentaines
    centaine centaines millier milliers huitaine huitaines"""
)

NUMBER_WORDS_EN = _words(
    """two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen
    eighteen nineteen twenty thirty forty fifty sixty seventy eighty ninety hundred hundreds thousand thousands
    million millions billion billions first second third thirds half halves twice percent dozen dozens"""
)

NUMBER_WORDS = NUMBER_WORDS_FR | NUMBER_WORDS_EN

NUMBER_BIGRAMS = frozenset({"pour cent", "pour mille", "في المايه", "per cent"})

VAGUE_QUANTIFIERS = _words(
    """plusieurs quelques quelque aucun aucune nul nulle tous toutes chacun chacune nombreux nombreuses
    majorite minorite plupart several few many most none all every each
    عده عديد العديد بعض معظم اغلب اغلبيه اقليه جميع كافه الكل كثير قليل برشا شويه
    barcha chwaya"""
)

VAGUE_BIGRAMS = frozenset({"la plupart", "la majorite", "حتي واحد"})

COUNTED_QUANTIFIERS = _words("chaque كل")

COUNT_ARTICLES = _words("un une one")  # accents kept; `a` and `an` are not here: in French `a` is the verb "avoir"

COUNTED_NOUNS = _words(
    """jour jours journee journees semaine semaines mois an ans annee annees heure heures minute minutes
    marche marches lot lots appel appels offre offres alerte alertes dossier dossiers seance seances
    session sessions etape etapes commission commissions retard retards delai delais relance relances
    point points dinar dinars projet projets tender tenders day days week weeks month months year years
    hour hours alert alerts file files step steps delay delays
    يوم ايام اسبوع اسابيع شهر اشهر سنه سنوات ساعه صفقه صفقات طلب قسط اقساط تنبيه تنبيهات ملف ملفات
    جلسه جلسات مرحله مراحل لجنه تاخير نقطه دينار عرض عروض مارشي مارشيات نهار"""
)

COUNT_ADJACENT = _words(
    """seul seule seuls seules unique uniques supplementaire supplementaires autre autres premier premiere
    dernier derniere demi quart moitie tiers double triple dizaine douzaine vingtaine centaine millier
    plusieurs quelques plupart majorite minorite single only more other extra"""
)

_MULTIPLIERS = _words("mille million milliard الف مليون مليار ملاين")

UNIT_WORDS = (
    _words(
        """jour jours journee journees semaine semaines mois an ans annee annees heure heures minute minutes
        trimestre trimestres semestre semestres ouvrable ouvrables ouvre ouvres calendaire calendaires
        dinar dinars dt tnd kdt mdt millime millimes euro euros dollar dollars pourcent pourcentage pourcentages
        point points fois k day days week weeks month months year years percent times
        يوم ايام يوما نهار نهارات اسبوع اسابيع جمعه جمعات شهر اشهر شهور سنه سنوات سنين عام اعوام ساعه ساعات
        دينار دنانير مليم مليمات ملاليم بالمايه بالميه نقطه نقاط مره مرات"""
    )
    | _MULTIPLIERS
)

SIGN_WORDS = _words("moins negatif negative minus سالب ناقص")

MEASURED_WORDS = _words(
    """mesure mesuree mesures mesurees constate constatee constates constatees observe observee observes observees
    certain certaine certains certaines reel reelle reels reelles measured موكد مقاس فعلي حقيقي"""
)

# Arabic and Tunisian numerals by stem (normalised). "exact": a stem candidate equals the stem; "contained": the
# stem is a substring of a candidate unless the word starts with an allow-list prefix.
ARABIC_STEMS: tuple[Stem, ...] = (
    Stem("صفر", "exact"),
    Stem("واحد", "contained"),
    Stem("احد", "exact"),
    Stem("احدي", "exact"),
    Stem("وحد", "exact"),
    Stem("اثن", "contained", ("اثناء",)),
    Stem("ثنت", "exact"),
    Stem("زوز", "exact"),
    Stem("زوج", "exact"),
    Stem("ثلاث", "contained", ("ثلاثاء",)),
    Stem("تلات", "contained"),
    Stem("تلاث", "contained"),
    Stem("اربع", "contained", ("اربعاء",)),
    Stem("ربع", "exact"),
    Stem("خمس", "exact"),
    Stem("ست", "exact"),
    Stem("سدس", "exact"),
    Stem("سبع", "contained"),
    Stem("ثمان", "contained", ("اثمان",)),
    Stem("ثمني", "exact"),
    Stem("تسع", "exact"),
    Stem("عشر", "exact"),
    Stem("طاش", "contained"),
    Stem("طناش", "contained"),
    Stem("حداش", "exact"),
    Stem("ثالث", "contained"),
    Stem("رابع", "contained"),
    Stem("خامس", "contained"),
    Stem("سادس", "contained"),
    Stem("سابع", "contained"),
    Stem("ثامن", "contained"),
    Stem("تاسع", "contained"),
    Stem("عاشر", "contained"),
    Stem("اول", "exact"),
    Stem("اولي", "exact"),
    Stem("ثاني", "exact"),
    Stem("ثان", "exact"),
    Stem("ماي", "contained", ("حماي", "رماي", "مايو", "تماي")),
    Stem("مي", "exact"),
    Stem("ميه", "exact"),
    Stem("ميت", "exact"),
    Stem("ميات", "exact"),
    # hundreds written as one word after a short unit stem (`خمسمية`): the unit stems are exact, so the
    # compound is listed here
    Stem("خمسمي", "contained"),
    Stem("ستمي", "contained"),
    Stem("تسعمي", "contained"),
    Stem("ربعمي", "contained"),
    Stem("ثمنمي", "contained"),
    Stem("تلتمي", "contained"),
    Stem("احداش", "exact"),
    Stem("تلت", "exact"),
    Stem("الف", "exact"),
    Stem("الاف", "exact"),
    Stem("مليون", "contained"),
    Stem("ملاي", "contained"),
    Stem("ملاين", "contained"),
    Stem("مليار", "contained"),
    Stem("نصف", "exact"),
    Stem("ثلث", "exact"),
    Stem("ضعف", "exact"),
    Stem("اضعاف", "exact"),
)

_ARABIZI_CONTAINED = (
    "wahed wehed wahda zouz zouj thnin tnin tleth tlath thleth thlath arba khams sebaa thman tmen tesaa tisaa "
    "achra ashra ichrin ashrin mitin malyoun melyoun milyar alaf"
).split()
_ARABIZI_EXACT = "alf mia mya miya sett setta sitta noss nouss".split()
# spellings the table above leaves out (found by the generators): `tlata`, `sabaa`, `tmanya`, `sittin`, ...
_ARABIZI_CONTAINED += (
    "tlet tlat thlet thlat wehda tnayn thneyn thnayn sabaa sbaa thmen tman tissaa achara achrin malayen malayin rbaa"
).split()
_ARABIZI_EXACT += ["sitt"]

ARABIZI_STEMS: tuple[Stem, ...] = tuple(Stem(s, "contained") for s in _ARABIZI_CONTAINED) + tuple(
    Stem(s, "exact") for s in _ARABIZI_EXACT
)

PROCLITICS = ("وال", "فال", "بال", "كال", "لل", "ال", "و", "ف", "ب", "ل", "ك", "س")
ENDINGS = ("تين", "تان", "ين", "ون", "ان", "ات", "ا", "ه", "ي")
ARABIZI_PREFIXES = ("wel", "bel", "fel", "el", "w", "b", "l", "f")
ARABIZI_ENDINGS = ("een", "ine", "in", "at", "a")
