import pytest

from modules.dalila_widget.origins import normalize_origin


@pytest.mark.parametrize("raw,expected", [
    ("https://a.example", "https://a.example"),
    ("https://A.Example:443", "https://a.example"),
    ("HTTPS://a.example/", "https://a.example"),
    ("https://a.example:8443", "https://a.example:8443"),
    ("http://localhost:8080", "http://localhost:8080"),
    ("http://127.0.0.1", "http://127.0.0.1"),
    ("http://localhost:80", "http://localhost"),
    ("https://localhost", "https://localhost"),
])
def test_accepted(raw, expected):
    assert normalize_origin(raw) == expected


@pytest.mark.parametrize("raw", [
    "http://a.example", "*", "null", "NULL", "https://a.example/path", "https://a.example?x=1",
    "https://a.example#f", "https://u@a.example", "https://u:p@a.example", "ftp://a.example", "",
    "https://*.a.example", "a.example", " https://a.example", "https://a.example:99999", "https://a.example:x",
    "https://", "http://localhost.evil.example",
])
def test_refused(raw):
    with pytest.raises(ValueError):
        normalize_origin(raw)
