"""proc_legal implementation: not built yet (stub)."""
from kernel.health import stub_health


def _planned(fn: str):
    raise NotImplementedError(f"proc_legal.{fn} is planned, not built yet")


def list_texts():
    _planned("list_texts")


def get_article(article, version):
    _planned("get_article")


def search(query, k):
    _planned("search")


def health():
    return stub_health("proc_legal", "proc_legal",
                       ["list_texts", "get_article", "search", "import_source"])
