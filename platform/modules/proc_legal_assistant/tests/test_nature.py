import pytest

from modules.proc_legal_assistant.nature import (
    category_of, detect_it, detect_nature, nature_of_tender_kind, resolve,
)


@pytest.mark.parametrize("question, nature", [
    ("un marché de travaux", "works"), ("أشغال بناء", "works"), ("لأشغال البناء", "works"),
    ("une fourniture de matériel", "supplies"), ("des fournitures", "supplies"), ("une acquisition", "supplies"),
    ("تزويد بمعدات", "supplies"), ("اقتناء معدات", "supplies"),
    ("un marché de services de nettoyage", "services"), ("des services de gardiennage", "services"),
    ("des services d'entretien", "services"), ("un marché de service", "services"), ("des prestations", "services"), ("une prestation", "services"),
    ("خدمات الحراسة", "services"),
    ("une étude", "studies"), ("des études", "studies"), ("دراسة جدوى", "studies"), ("دراسات", "studies"),
])
def test_each_lexicon_word(question, nature):
    assert detect_nature(question) == nature


def test_accents_and_case():
    assert detect_nature("ETUDES préalables") == "studies"
    assert detect_nature("Étude") == "studies"
    assert detect_nature("TRAVAUX") == "works"


def test_two_natures_give_none():
    assert detect_nature("travaux et fournitures") is None
    assert detect_nature("أشغال وخدمات") is None


def test_no_nature():
    assert detect_nature("quelle procédure ?") is None


def test_no_partial_word():
    assert detect_nature("travailleurs") is None
    assert detect_nature("servicemen") is None
    assert detect_nature("déservices") is None
    assert detect_nature("préétudes") is None


@pytest.mark.parametrize("question, it", [
    ("matériel informatique", True), ("logiciels", True), ("un logiciel", True), ("services télécoms", True),
    ("télécommunications", True), ("لوازم إعلامية", True), ("اتصالات", True),
    ("matériel non informatique", False), ("hors informatique", False), ("لوازم غير إعلامية", False),
    ("des fournitures", None),
    ("informatique et non informatique", None),
])
def test_it_markers(question, it):
    assert detect_it(question) is it


def test_non_it_is_not_read_as_it():
    assert detect_it("fournitures non informatiques") is False


def test_tender_kind():
    assert nature_of_tender_kind("works") == "works"
    assert nature_of_tender_kind("study") == "studies"
    assert nature_of_tender_kind("supplies_services") is None
    assert nature_of_tender_kind("supervision") is None
    assert nature_of_tender_kind(None) is None


@pytest.mark.parametrize("nature, it, category", [
    ("works", None, "works"), ("works", True, "works"), ("works", False, "works"),
    ("supplies", True, "it_telecom_studies_and_supplies"),
    ("supplies", False, "other_supplies_and_services"),
    ("supplies", None, None),
    ("studies", True, "it_telecom_studies_and_supplies"),
    ("studies", False, "other_studies"),
    ("studies", None, None),
    ("services", None, "other_supplies_and_services"),
    ("services", True, "other_supplies_and_services"),
    (None, True, None),
])
def test_categories(nature, it, category):
    assert category_of(nature, it) == category


def test_resolve_from_question():
    r = resolve("travaux de 350000 DT")
    assert (r.nature, r.category, r.source) == ("works", "works", "question")
    assert r.tender_nature is None and r.question_nature == "works"


def test_resolve_unknown():
    r = resolve("quelle procédure ?")
    assert (r.nature, r.category, r.source) == (None, None, "unknown")


def test_resolve_supplies_needs_marker():
    assert resolve("des fournitures").category is None
    assert resolve("des fournitures informatiques").category == "it_telecom_studies_and_supplies"


def test_tender_works_against_question_supplies():
    r = resolve("des fournitures non informatiques", "works")
    assert (r.nature, r.category, r.source) == ("works", "works", "tender")
    assert r.tender_nature == "works" and r.question_nature == "supplies"


def test_tender_nature_without_question_nature():
    r = resolve("quelle procédure ?", "study")
    assert (r.nature, r.source, r.category) == ("studies", "tender", None)
    assert resolve("étude informatique", "study").category == "it_telecom_studies_and_supplies"


def test_tender_kind_unknown_falls_back_to_question():
    r = resolve("des prestations", "supplies_services")
    assert (r.nature, r.source) == ("services", "question")


def test_service_as_organisational_unit_is_not_a_nature():
    assert detect_nature("Le service des marchés demande la procédure pour des travaux de 300 000 DT") == "works"
    for q in ("le service des achats", "le service juridique", "le service financier", "chef de service",
              "le service des marchés"):
        assert detect_nature(q) is None


def test_services_unambiguous_forms():
    assert detect_nature("un marché de services de nettoyage") == "services"
    assert detect_nature("prestations de services") == "services"


JURY_FR = "L'AFI souhaite acquérir 50 ordinateurs. Aide-moi à préparer ce marché."
JURY_AR = "تريد الوكالة شراء 50 حاسوبا. ساعدني على إعداد هذه الصفقة."


@pytest.mark.parametrize("question", [
    "acquérir des licences", "L'AFI veut acquérir un véhicule", "il faut acheter du mobilier", "un achat de mobilier",
    "des achats de mobilier", "des ordinateurs", "du matériel informatique", "des équipements de bureau",
    "to purchase furniture", "we are buying chairs", "50 computers", "50 laptops",
    "شراء أثاث", "لشراء أثاث", "اقتناء معدات", "50 حواسيب", "٥٠ حاسوب", "تجهيزات مكتبية", "نشري كمبيوترات",
])
def test_supplies_words(question):
    assert detect_nature(question) == "supplies"


def test_ordinateurs_is_it():
    assert detect_it("acquérir 50 ordinateurs") is True
    assert detect_it("des ordinateurs portables et des imprimantes") is True
    assert detect_it("des postes de travail") is True


def test_hawasib_is_it():
    assert detect_it("شراء 50 حاسوبا") is True
    assert detect_it("شراء حواسيب") is True


def test_achat_and_travaux_stays_none():
    assert detect_nature("achat et pose de carrelage, travaux de peinture") is None


def test_goods_nouns_never_override_a_named_nature():
    assert detect_nature("travaux d'équipement") == "works"
    assert detect_nature("des prestations de maintenance des ordinateurs") == "services"
    assert detect_nature("une étude sur le matériel informatique") == "studies"


def test_matériel_alone_is_not_a_nature():
    assert detect_nature("matériel de chantier") is None


def test_service_des_achats_names_nothing():
    assert detect_nature("le service des achats") is None
    assert detect_nature("les services des achats") is None
    assert detect_nature("le service des achats demande des travaux") == "works"


def test_jury_sentence_is_it_supplies():
    for question in (JURY_FR, JURY_AR):
        assert detect_nature(question) == "supplies"
        assert detect_it(question) is True
        assert resolve(question).category == "it_telecom_studies_and_supplies"
        assert category_of(detect_nature(question), detect_it(question)) == "it_telecom_studies_and_supplies"
