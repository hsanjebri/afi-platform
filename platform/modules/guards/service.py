"""guards implementation: not built yet (stub)."""


def _planned(fn: str):
    raise NotImplementedError(f"guards.{fn} is planned, not built yet")


def label_document(document_type):
    _planned("label_document")


def label_field(record_type, field):
    _planned("label_field")


def label_fields(record_type, fields):
    _planned("label_fields")


def payload_digest(text):
    _planned("payload_digest")


def redact_personal_data(text, known_names=None):
    _planned("redact_personal_data")


def pseudonymise(request):
    _planned("pseudonymise")


def restore(text, issued):
    _planned("restore")


def scan_outbound(request):
    _planned("scan_outbound")


def record_egress(record):
    _planned("record_egress")


def list_egress(since=None, limit=100):
    _planned("list_egress")


def wrap_untrusted(text, source):
    _planned("wrap_untrusted")
