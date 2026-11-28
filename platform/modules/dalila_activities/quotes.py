"""Quote check: a quote is accepted only if it is a slice of the page text, whitespace aside.

Deliberately separate from the vocabulary matcher: no case, accent, apostrophe or Unicode folding here.
"""


def collapse_whitespace(text: str) -> str:
    """Turn every run of whitespace (``str.isspace``) into one ASCII space and trim the ends; nothing else changes."""
    return " ".join(text.split())


def quote_on_page(quote: str, page_text: str) -> bool:
    """True when the collapsed quote is not empty and is a substring of the collapsed page text."""
    collapsed = collapse_whitespace(quote)
    return bool(collapsed) and collapsed in collapse_whitespace(page_text)
