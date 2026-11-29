from modules.insights.ask_text import fold, term, tokens, variants


def folded(text):
    return [t.folded for t in tokens(text)]


def test_arabic_acceptance_tokens():
    toks = tokens("كم عدد طلبات العروض المتأخرة في صفاقس ؟")
    assert [t.folded for t in toks] == ["كم", "عدد", "طلبات", "العروض", "المتاخره", "في", "صفاقس"]
    assert "متاخره" in toks[4].variants
    assert toks[4].written == "المتأخرة"


def test_prefix_combinations():
    for word in ("وبصفاقس", "بالصفاقس", "لصفاقس", "فصفاقس", "فيصفاقس", "للصفاقس", "صفاقس"):
        assert "صفاقس" in variants(word), word


def test_as_written_first_and_two_letters_kept():
    assert variants("باجه")[0] == "باجه"
    assert "اجه" in variants("باجه")
    assert variants("بباجه")[0] == "بباجه" and "باجه" in variants("بباجه")
    for word in ("باجه", "وبصفاقس", "في", "ال", "بن", "لل", "ولا", "الي"):
        assert all(len(v) >= 2 for v in variants(word)), word
    assert variants("في") == ("في",)


def test_french_accents_and_apostrophes():
    assert folded("d’offres") == ["d", "offres"]
    assert folded("d'offres") == ["d", "offres"]
    assert fold("Médenine") == "medenine"
    assert [t.written for t in tokens("d’offres")] == ["d", "offres"]


def test_j120_token():
    for text in ("J120", "j-120", "J 120"):
        toks = tokens(f"offres {text} proches")
        assert [t.folded for t in toks] == ["offres", "j120", "proches"], text
    assert tokens("J 120")[0].written == "J 120"
    assert folded("j 12") == ["j", "12"]


def test_arabic_indic_digits_and_diacritics():
    assert folded("١٢٠") == ["120"]
    assert folded("صَفَاقِس") == ["صفاقس"]
    assert folded("مـتـأخرة") == ["متاخره"]


def test_term_removes_leading_article():
    assert term("المتأخرة") == ("متاخره",)
    assert term("appels d'offres") == ("appels", "d", "offres")
    assert term("الي") == ("الي",)
