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
    centaine centaines millier milliers huitaine huitaines
    couple couples paire paires trio trios duo duos pourcent pourcents"""
)

# every noun in -aine built from a number: dizaine, cinquantaine, quarantaine, soixantaine, neuvaine, ...
_AINE_PREFIXES = (
    "diz onz douz treiz quatorz quinz seiz vingt trent quarant cinquant soixant septant huitant octant nonant cent "
    "neuv huit"
).split()
NUMBER_WORDS_FR = NUMBER_WORDS_FR | frozenset(p + e for p in _AINE_PREFIXES for e in ("aine", "aines"))

NUMBER_WORDS_EN = _words(
    """two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen
    eighteen nineteen twenty thirty forty fifty sixty seventy eighty ninety hundred hundreds thousand thousands
    million millions billion billions first second third thirds half halves twice percent dozen dozens
    one zero fourth fifth sixth seventh eighth ninth tenth fourths fifths quarter quarters thrice"""
)

NUMBER_WORDS = NUMBER_WORDS_FR | NUMBER_WORDS_EN

# German and Turkish numbers are kept apart on purpose: `on` (ten, Turkish) and `ein` (one, German) are ordinary
# French and English words, so they must never enter the shared `NUMBER_WORDS` read with `language=None`. The gate
# reads these two sets only when the reply language is `de` or `tr`.
NUMBER_WORDS_DE = _words(
    """null eins ein eine einen einem einer eines zwei drei vier funf sechs sieben acht neun zehn elf zwolf
    dreizehn vierzehn funfzehn sechzehn siebzehn achtzehn neunzehn zwanzig dreissig vierzig funfzig sechzig
    siebzig achtzig neunzig hundert tausend million millionen milliarde milliarden
    erste erster erstes ersten zweite zweiter zweites zweiten dritte dritter drittes dritten vierte vierter
    viertes vierten funfte funfter funftes funften sechste sechster sechstes sechsten siebte siebter siebtes
    siebten achte achter achtes achten neunte neunter neuntes neunten zehnte zehnter zehntes zehnten
    halfte halbes halber doppelt doppelte dreifach"""
)

NUMBER_WORDS_TR = _words(
    """sifir bir iki uc dort bes alti yedi sekiz dokuz on yirmi otuz kirk elli altmis yetmis seksen doksan yuz
    bin milyon milyar birinci ikinci ucuncu dorduncu besinci altinci yedinci sekizinci dokuzuncu onuncu
    yarim yarisi ceyrek kat"""
)

NUMBER_BIGRAMS = frozenset({"pour cent", "pour mille", "في المايه", "per cent"})

VAGUE_QUANTIFIERS = _words(
    """plusieurs quelques quelque aucun aucune nul nulle tous toutes chacun chacune nombreux nombreuses
    majorite minorite plupart several few many most none all every each some both numerous multiple various
    عده عديد العديد بعض معظم اغلب اغلبيه اقليه جميع كافه الكل كثير قليل برشا شويه
    barcha chwaya
    beaucoup peu tout toute
    بضع كلها كلهم مجمل جل"""
) | _words(
    # German: `alle` and `manche` stay out (French « allé », « manche »)
    """mehrere einige wenige viele jede jeder jedes jeden keines keine kein kaum zahlreiche meist meisten"""
) | _words(
    # Turkish: `her` stays out (English « her »), like the Turkish `on` of the number words
    """birkac bazi bircok cok az tum butun hic kimi birhayli"""
)

VAGUE_BIGRAMS = frozenset(
    {
        "la plupart", "la majorite", "حتي واحد", "bon nombre", "la totalite",
        "a few", "a lot", "a number", "a couple", "the majority", "the bulk",
    }
)

# rejected before a counted noun: « chaque jour », « l'ensemble des marchés »
COUNTED_QUANTIFIERS = _words("chaque كل ensemble totalite")

COUNT_ARTICLES = _words("un une one")  # accents kept; `a` and `an` are not here: in French `a` is the verb "avoir"

# English count words are kept apart: the English article rule (`numerals.word_problems`) reads them. A word that is
# also French (minute, lot, point, session, dinar) stays in the French part too.
COUNTED_NOUNS_EN = _words(
    """tender tenders day days week weeks month months year years hour hours alert alerts file files step steps
    delay delays contract contracts committee committees deadline deadlines offer offers item
    items procedure procedures bid bids lot lots point points session sessions dinar dinars minute minutes"""
)

_COUNTED_NOUNS_FR = _words(
    """jour jours journee journees semaine semaines mois an ans annee annees heure heures minute minutes
    marche marches lot lots appel appels offre offres alerte alertes dossier dossiers seance seances
    session sessions etape etapes commission commissions retard retards delai delais relance relances
    point points unite unites dinar dinars projet projets
    يوم ايام اسبوع اسابيع شهر اشهر سنه سنوات ساعه صفقه صفقات طلب قسط اقساط تنبيه تنبيهات ملف ملفات
    جلسه جلسات مرحله مراحل لجنه تاخير نقطه دينار عرض عروض مارشي مارشيات نهار"""
)

COUNTED_NOUNS = _COUNTED_NOUNS_FR | COUNTED_NOUNS_EN

COUNT_ADJACENT = _words(
    """seul seule seuls seules unique uniques supplementaire supplementaires autre autres premier premiere
    dernier derniere demi quart moitie tiers double triple dizaine douzaine vingtaine centaine millier
    plusieurs quelques plupart majorite minorite single only more other extra
    another additional remaining sole couple pair"""
)

# Arabic has no counting article: these words count when a counted noun or a unit sits next to them
COUNT_ADJACENT_AR = _words("وحيد وحيده")

_MULTIPLIERS = _words("mille million milliard الف مليون مليار ملاين")

UNIT_WORDS_EN = _words(
    """day days week weeks month months year years percent times minute minutes hour hours
    semester semesters fortnight fortnights quarter quarters working business calendar dinar dinars tnd dt"""
)

_UNIT_WORDS_FR = _words(
    """jour jours journee journees semaine semaines mois an ans annee annees heure heures minute minutes
    trimestre trimestres semestre semestres ouvrable ouvrables ouvre ouvres calendaire calendaires
    dinar dinars dt tnd kdt mdt millime millimes euro euros dollar dollars pourcent pourcentage pourcentages
    point points unite unites fois k
    يوم ايام يوما نهار نهارات اسبوع اسابيع جمعه جمعات شهر اشهر شهور سنه سنوات سنين عام اعوام ساعه ساعات
    دينار دنانير مليم مليمات ملاليم بالمايه بالميه نقطه نقاط مره مرات"""
) | _MULTIPLIERS

# German and Turkish units join the shared set: they carry no French or English collision (`Tag`, `gün` and `ay`
# are left out — English « tag », « gun », and a rare English « ay »). A unit is a fact whichever language the
# visitor reads, so the shared set is the right scope.
_UNIT_WORDS_DE = _words(
    """hektar hektare quadratmeter quadratmetern quadratkilometer quadratkilometern meter metern kilometer
    kilometern monat monate monaten woche wochen tage tagen jahr jahre jahren stunde stunden minute minuten
    prozent euro dinar dinare"""
)

_UNIT_WORDS_TR = _words(
    """hektar metre metrekare kilometre donum hafta haftalar yil yillar saat dakika dakikalar yuzde euro dinar
    lira"""
)

UNIT_WORDS = _UNIT_WORDS_FR | UNIT_WORDS_EN | _UNIT_WORDS_DE | _UNIT_WORDS_TR

# `a` is also the French verb "avoir" (« il a retard »): the English article rule has its own sets, read only
# against English count words, so French replies are judged as before. Derived, never edited by hand.
EN_COUNT_WORDS = COUNTED_NOUNS_EN | UNIT_WORDS_EN
# the two-word window (« a long week ») reads only the words that are not also French count or unit words
EN_ONLY_COUNT_WORDS = EN_COUNT_WORDS - _COUNTED_NOUNS_FR - _UNIT_WORDS_FR
COUNT_ARTICLES_EN = _words("a an another")
EN_MODIFIERS = _words("whole full entire further working business calendar")
EN_COUNT_ADJACENT = _words("single only extra additional couple pair dozen handful")

SIGN_WORDS = _words("moins negatif negative minus سالب ناقص")

MEASURED_WORDS = _words(
    """mesure mesuree mesures mesurees constate constatee constates constatees observe observee observes observees
    certain certaine certains certaines reel reelle reels reelles measured observed actual actually real verified proven simulated
    simule simulee simules simulees avere averee averes averees
    موكد مقاس فعلي حقيقي محاكاه ثابت قياس"""
)

# « confirmé » is a measured claim only when it is said of a risk (a risk word within six words)
CONFIRMED_WORDS = _words("confirme confirmee confirmes confirmees confirmed")
RISK_WORDS = _words("risque risques risk risks خطر مخاطر")

# Arabic and Tunisian numerals by stem (normalised). "exact": a stem candidate equals the stem; "contained": the
# stem is a substring of a candidate unless the word starts with an allow-list prefix.
SUFFIXES = ("ها", "هم", "هن", "هما", "كم", "نا")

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
    # twice (`مرة` as a count), fractions with a pronoun suffix, Tunisian forms, half, decimal point
    Stem("مره", "exact"),
    Stem("مرتين", "exact"),
    Stem("مرتان", "exact"),
    Stem("جوج", "exact"),
    Stem("ثنين", "exact"),
    Stem("ثنان", "exact"),
    Stem("ثنتين", "exact"),
    Stem("ثنتان", "exact"),
    Stem("ثناي", "exact"),  # `ثنائي`, `ثنائية`, `ثنائيا`
    Stem("ثنايي", "exact"),
    Stem("ستاش", "contained"),
    Stem("تناش", "contained"),
    Stem("تمنيه", "exact"),
    Stem("تمانيه", "exact"),
    Stem("تمان", "exact"),
    Stem("تمانين", "exact"),
    Stem("بضع", "exact"),
    Stem("نص", "exact"),
    Stem("فاصله", "exact"),
    Stem("دزينه", "exact"),
) + tuple(
    Stem(base + suffix, "exact") for base in ("ربع", "ثلث", "نصف", "خمس", "سدس", "عشر") for suffix in SUFFIXES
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
# spellings added by the audit; `nos` stays out on purpose (French « nos »)
_ARABIZI_CONTAINED += (
    "thalatha thelatha arbea echra hdhech hdech hdach tnach tnash thnach sittach tsaatach sabeen miyya alfein "
    "milyoun thulth rubaa roubaa khoms wahid"
).split()
_ARABIZI_EXACT += "jouj jouz juj mit miet elf alef nus talt ahad ehda ahed".split()

ARABIZI_STEMS: tuple[Stem, ...] = tuple(Stem(s, "contained") for s in _ARABIZI_CONTAINED) + tuple(
    Stem(s, "exact") for s in _ARABIZI_EXACT
)

PROCLITICS = ("وال", "فال", "بال", "كال", "لل", "ال", "و", "ف", "ب", "ل", "ك", "س")
ENDINGS = ("تين", "تان", "ين", "ون", "ان", "ات", "ا", "ه", "ي")
ARABIZI_PREFIXES = ("wel", "bel", "fel", "el", "w", "b", "l", "f")
ARABIZI_ENDINGS = ("een", "ine", "in", "at", "a")
