import pytest

from modules.proc_legal_assistant.intent import is_preparation_request


@pytest.mark.parametrize("question", [
    "L'AFI souhaite acquérir 50 ordinateurs. Aide-moi à préparer ce marché.",
    "Aide-moi à préparer ce marché", "aide moi à préparer un marché de travaux", "Je dois préparer un appel d'offres",
    "Peux-tu préparer le marché des ordinateurs ?", "Prépare ce marché s'il te plaît",
    "تريد الوكالة شراء 50 حاسوبا. ساعدني على إعداد هذه الصفقة.", "ساعدني في إعداد صفقة", "ساعدني في تحضير هذه الصفقة",
    "أريد إعداد هذه الصفقة", "Help me prepare this tender", "help me to prepare a purchase",
    "Please prepare this procurement", "nḥaḍḍar ṣafqa", "nhaddar safqa jdida", "نحضر صفقة", "نجهز في صفقة",
])
def test_preparation_requests(question):
    assert is_preparation_request(question)


@pytest.mark.parametrize("question", [
    "Quelle procédure pour 150 000 DT ?", "Quelle est la commission compétente pour des travaux de 300 000 DT ?",
    "Que dit l'article 50 ?", "Où en est le marché 12 ?", "ما هي المسطرة لمبلغ 150000 دينار؟",
    "Which procedure applies to 150,000 TND?", "Le service prépare les documents", "préparer le café",
])
def test_other_questions(question):
    assert not is_preparation_request(question)
