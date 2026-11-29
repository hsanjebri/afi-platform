"""Does a question ask to be guided through preparing a tender? Read only: it adds a hint, never an action."""
import re

from modules.proc_legal_assistant.texts import normalise

_PREPARE = (
    # French: "préparer ce marché", "aide-moi à préparer un marché", "prépare l'appel d'offres"
    r"(?<!\w)prepar(?:er|e|ons|ez)\s+(?:\w+\s+){0,2}?(?:ce|cet|un|le|mon|notre|l')\s*(?:marche|appel d'offres?|ao|achat|dossier)",
    r"(?<!\w)aide[- ]moi a prepar",
    # English
    r"(?<!\w)help me (?:to )?prepare(?!\w)",
    r"(?<!\w)prepare (?:this|a|the|my|our) (?:tender|purchase|procurement|contract|call for tenders?)",
    # Arabic: "ساعدني في/على إعداد/تحضير هذه الصفقة"
    r"(?:ساعدني|ساعدوني)\s+(?:في|على)\s+(?:اعداد|تحضير|تهيئه)",
    r"(?:اعداد|تحضير|تهيئه)\s+(?:هذه |هذا )?(?:ال)?(?:صفقه|شراء|طلب عروض)",
    # Tunisian: "nḥaḍḍar ṣafqa" (accents and dots are removed by the normalisation)
    r"(?<!\w)(?:nhad+ar|nhadhar|n7add?ar)\s+(?:(?:fi|li)\s+)?(?:el |l)?safqa",
    r"(?:نحضر|نجهز|نعد)\s+(?:في\s+)?(?:ال)?صفقه",
)
_PATTERN = re.compile("|".join(f"(?:{p})" for p in _PREPARE))


def is_preparation_request(question: str) -> bool:
    """True when the question reads as a request to prepare a tender, in French, Arabic, English or Tunisian."""
    return bool(_PATTERN.search(normalise(question)))
