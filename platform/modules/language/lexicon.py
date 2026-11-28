"""Word lists used by the language detector (cues) and the Arabizi converter.

Plain constants, chosen from general linguistic knowledge only. A word sits in at most one list per
script: a word shared by two varieties is not a cue for either. Weight 2 marks a word distinctive of
its language or variety, weight 1 a common function word. Latin words are lowercase single tokens;
Arabic words are already folded (no hamza seat, ta marbuta written ه, alef maqsura written ي, no
tashkeel, no tatweel).
"""

from __future__ import annotations


def _weights(ones: str, twos: str) -> dict[str, int]:
    out: dict[str, int] = {}
    for weight, block in ((1, ones), (2, twos)):
        for word in block.split():
            if word in out:
                raise ValueError(f"duplicate lexicon entry: {word!r}")
            out[word] = weight
    return out


_FR = _weights(
    ones="""je tu nous vous ils elles est sont avec pour dans sur une les du au aux et ou mais donc
    car pas que qui quoi comment pourquoi quand suis être avoir fait très bien tout cette ces ce
    cela aussi alors bonne chez entre sans sous avant après depuis était faire peut peux quel
    quelle voici voilà""",
    twos="""bonjour bonsoir merci madame monsieur salut cordialement veuillez svp besoin délai marché
    offre journée""",
)

_EN = _weights(
    ones="""of to is are were with for this that these those have has had would could should from
    about do does my it be been there here you your we our they their but not any some each every
    other than then them very also only without between after before when where
    tender tenders deadline deadlines expire expires expiry status risk show""",
    twos="""the and thank thanks please hello dear regards sincerely what why how which who meant""",
)

_DE = _weights(
    ones="""der die das ist nicht ein eine sie wir ihr er es mit für von zu auf auch aber oder wenn
    wie was wer wo warum sehr habe haben sind wird werden kann können nach bei über noch nur
    schon doch jetzt hier dort morgen tag""",
    twos="""und ich dass danke bitte guten herr frau freundlichen grüßen grüße geehrte geehrter""",
)

_TR = _weights(
    ones="""ve bir bu şu ile ama biz siz onlar var yok daha gibi kadar sonra önce şimdi burada orada
    olarak olan bile hiç tüm bütün ise veya eğer iyi güzel tamam kim ne
    hangi ben bana bize mi mu misiniz miyiz musunuz yarin tekrar""",
    twos="""için çok değil merhaba teşekkür teşekkürler lütfen sayın saygılarımla nasıl neden nerede
    çünkü hayır evet günaydın icin cok degil tesekkur tesekkurler lutfen nasil""",
)

# Words that are ordinary standard Arabic are not dialect cues, even when a dialect also uses them. Removed:
# ماشي walking (active participle), قاع bottom (of the sea, of a valley), نبي prophet, شن (he) launched (an attack),
# زي attire, كاين and كاينه being, creature (written كائن), اني "indeed I" (written إني), بكره morning (written بكرة),
# زين adornment (also a name), عليا upper (feminine of أعلى), فمه his mouth, مالا money (accusative), نحب we love,
# تنجم it results (as in "تنجم عن"), بربي "by my Lord".
# In the Latin list, words that are also given names, place-name elements or short function-like strings are
# weight 1 at most: ena inti hna barra ahla ahlen saha wallah el elli bech tawa kifah behi fama.

# Tunisian in Latin script (Arabizi): digits stand for Arabic letters (3 = ع, 7 = ح, 9 = ق, 5 = خ).
_AEB_LATN = _weights(
    ones="""ena inti houwa hiya hna e7na bech barra tawa nheb marhbe ahla ahlen saha sahha
    wallah yesser 3ala 3ad 9bal 9olt b3ad 7at 7ata 5ater 7aja 3ayech 3ichek ye3tik 3andek 3andou
    n7ebek mta3i mta3ek mrigel el elli lazem ba3d tnajem kifah behi fama""",
    twos="""3aslema n7eb mta3 3andi ya5i 9adech sba7 3lech 5ouya 7abibi 9ahwa ma3andich chnowa chniya
    barcha yezzi famma mouch moush kifech khouya chkoun mte3""",
)

_AR = _weights(
    ones="""هناك يمكن يجب لان اذا حتي بينما منذ خلال لدينا هذا هذه ذلك تلك يتم تم كذلك الان وقد نحن
    انتم هل لذلك لذا بشكل جميع كما حيث ايضا لكن""",
    twos="""الذي التي الذين اللذين لقد سوف ماذا لماذا عندما""",
)

_AEB_ARAB = _weights(
    ones="""موش ماهوش ماهيش مانيش ماكش ماناش علخاطر ياخي زادا وقتاه شبيك
    يزي يزيك باهيه اشنوه ننجم""",
    twos="""برشا برشه باهي شنوا شنيه عسلامه يعيشك عيشك هكاكه شنوه قداش هكا""",
)

_ARQ_ARAB = _weights(
    ones="""كاش ماكاش ماكانش تاعي تاعك تاعنا زعما بلاك مبعد نحوس تحوس حوس كيراك نتي
    نتوما هوما راني راك راهو راهي رانا خويا تبغو نبغو""",
    twos="""واش دروك بزاف تاع بصح نبغي تبغي يبغي كيفاه علاه شحال هدره نتا""",
)

_AYL_ARAB = _weights(
    ones="""يبي نبو تبو يبو شنهي هني هنيا دوغري ليش مش كيفك خوي بوي ايوا احنا انتوما ماني
    مبارح بكري منهو وينهو امبارح""",
    twos="""تبي شنهو هكي توا شلونك هلبه""",
)

LATN: dict[str, dict[str, int]] = {
    "fr": _FR,
    "en": _EN,
    "de": _DE,
    "tr": _TR,
    "aeb": _AEB_LATN,
}

ARAB: dict[str, dict[str, int]] = {
    "ar": _AR,
    "aeb": _AEB_ARAB,
    "arq": _ARQ_ARAB,
    "ayl": _AYL_ARAB,
}

# Latin words of the French, English, German and Turkish lists.
FOREIGN_LATIN_WORDS: frozenset[str] = frozenset(
    word for lang in ("fr", "en", "de", "tr") for word in LATN[lang]
)

# Arabizi words that carry a digit (3, 7, 9, 5, 2).
ARABIZI_WORDS: frozenset[str] = frozenset(
    w for w in LATN["aeb"] if any(c.isdigit() for c in w)
)

# Tunisian Latin words made of letters only that no other Latin list contains: safe to convert.
CONVERT_LEXICON: frozenset[str] = (
    frozenset(w for w in LATN["aeb"] if w.isalpha()) - FOREIGN_LATIN_WORDS
)

# Closed list of identifier prefixes, at least two letters each; a single letter is never a prefix.
IDENTIFIER_PREFIXES: frozenset[str] = frozenset(
    {
        "lot", "ref", "réf", "art", "num", "id", "no", "nr", "nb", "tva", "ao", "item", "page",
        "zone", "bloc", "html", "mp", "covid", "co", "km", "cm", "mm", "dm", "kg", "ha",
    }
)


def identifier_shaped(token: str, foreign_words: set[str] | frozenset[str]) -> bool:
    """True for a letters-then-digits token that looks like an identifier, not like Arabizi.

    Either an identifier prefix followed by digits only (`lot7`, `html5`, `no12`), or a word of the
    French, English, German or Turkish lists with digits appended (`bonjour2`).
    """
    word = token.lower()
    end = len(word)
    while end > 0 and word[end - 1].isdigit():
        end -= 1
    if end == len(word) or end == 0:
        return False
    stem = word[:end]
    return stem in IDENTIFIER_PREFIXES or stem in foreign_words
