"""Number words to digits (#220): code only, French, written Arabic and derja, the rest of the text unchanged."""
import pytest

from modules.language import contract as language

convert = language.number_words_to_digits


@pytest.mark.parametrize("words,digits", [
    ("zéro", "0"), ("un mille", "1000"), ("deux", "2"), ("dix", "10"), ("onze", "11"), ("seize", "16"),
    ("dix-sept", "17"), ("vingt", "20"), ("vingt et un", "21"), ("soixante-dix", "70"), ("soixante-dix-sept", "77"),
    ("quatre-vingts", "80"), ("quatre-vingt-dix-neuf", "99"), ("cent", "100"), ("trois cents", "300"),
    ("mille", "1000"), ("deux mille", "2000"), ("deux mille cinq cents", "2500"),
    ("mille deux cent trente-quatre", "1234"), ("dix mille", "10000"), ("deux millions", "2000000"),
    ("2 mille", "2000"), ("DEUX MILLE", "2000"),
])
def test_french(words, digits):
    assert convert(words) == digits


@pytest.mark.parametrize("words,digits", [
    ("واحد و عشرين", "21"), ("اثنين", "2"), ("ثلاثة", "3"), ("خمسة و عشرين", "25"), ("عشرة", "10"),
    ("مية", "100"), ("مائة", "100"), ("ميتين", "200"), ("خمسمية", "500"), ("ثلاثمائة", "300"),
    ("مية و خمسين", "150"), ("ألف", "1000"), ("ألفين", "2000"), ("ثلاث آلاف", "3000"), ("عشرة آلاف", "10000"),
    ("ألفين و خمسمية", "2500"), ("ألفين وخمسمية", "2500"), ("ثلاث آلاف و خمسمية", "3500"), ("مليون", "1000000"),
])
def test_written_arabic(words, digits):
    assert convert(words) == digits


@pytest.mark.parametrize("words,digits", [
    ("زوز آلاف", "2000"), ("تلاتة آلاف", "3000"), ("خمسطاش", "15"), ("حداش ألف", "11000"), ("تمنية مية", "800"),
])
def test_derja(words, digits):
    assert convert(words) == digits


@pytest.mark.parametrize("text,out", [
    ("deux mille mètres carrés", "2000 mètres carrés"),
    ("نحب ألفين متر مربع", "نحب 2000 متر مربع"),
    ("je veux un terrain de deux mille cinq cents m2", "je veux un terrain de 2500 m2"),
    ("ولاية عشر", "ولاية 10"),
    ("Sfax et Sousse", "Sfax et Sousse"),       # « et » joins numbers only
    ("cinq mille ou six mille", "5000 ou 6000"),
    ("lot 12", "lot 12"),                        # digits stay as written
    ("5 000 m2", "5 000 m2"),                    # a digit run with thousand spaces is not summed
    ("12 34", "12 34"),
    ("", ""),
])
def test_the_rest_of_the_text_is_kept(text, out):
    assert convert(text) == out


@pytest.mark.parametrize("text", ["un terrain", "une zone", "أرض واحدة", "et", "و", "un"])
def test_a_lone_article_or_connector_stays_a_word(text):
    assert convert(text) == text
