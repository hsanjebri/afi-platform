"""dalila_sources: reads AFI's configured public pages and PDFs for Dalila, keeps the text with its link, and holds
back any document flagged by the injection gate until a person clears it.

Rules kept by this module:
- Only configured sources are fetched; everything fetched is data, never instructions: nothing is followed or run.
- The injection gate is code, not a model; this module makes no generation call.
- Personal data is removed before any text reaches retrieval; a flagged document is indexed only after a person
  confirms it (BF18), and that decision is written to the audit trail.
- Nothing fetched is written to a log line, an error message or an audit entry.
"""
