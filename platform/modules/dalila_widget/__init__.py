"""dalila_widget: the public channel of Dalila (embeddable widget and compatibility endpoint).

A conversation port (question, page context and language in; answer, sources and follow-ups out) is served by a
deterministic answerer with no model; every answer is labelled provisional. Sites call with a per-site key, bound to
allowed origins and rate-limited. Other modules use `contract.py` only.
"""
