from modules.retrieval.stopwords import content_lexemes


def test_function_words_leave_the_lexical_query():
    words = ["de", "des", "est", "le", "pénalités", "plafond", "quel", "retard"]
    assert content_lexemes(words) == ["pénalités", "plafond", "retard"]


def test_arabic_and_tunisian_function_words():
    assert content_lexemes(["شنوة", "في", "غرامات", "التأخير"]) == ["غرامات", "التأخير"]


def test_a_query_of_function_words_only_is_kept_whole():
    assert content_lexemes(["que", "est", "le"]) == ["que", "est", "le"]
