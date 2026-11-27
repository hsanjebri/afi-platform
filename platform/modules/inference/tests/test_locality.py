import pytest

from modules.inference.locality import (
    addresses_are_local,
    classify_address,
    effective_clearance,
    host_is_local_by_name,
    host_of,
)

ALLOW = ["models", "Ollama.Internal."]


@pytest.mark.parametrize(
    ("declared", "provider", "url", "allow", "expected"),
    [
        ("confidential", "fake", None, [], "confidential"),
        ("confidential", "ollama", "http://127.0.0.1:11434", [], "confidential"),
        ("confidential", "ollama", "http://127.255.0.1/v1", [], "confidential"),
        ("confidential", "ollama", "http://[::1]:11434/v1", [], "confidential"),
        ("confidential", "ollama", "http://[::ffff:127.0.0.1]:1/", [], "confidential"),
        ("confidential", "ollama", "http://localhost:11434", [], "confidential"),
        ("confidential", "ollama", "http://LocalHost:11434", [], "confidential"),
        ("confidential", "ollama", "http://localhost.:11434", [], "confidential"),
        ("confidential", "ollama", "http://user:pw@localhost:11434", [], "confidential"),
        ("confidential", "ollama", "https://models.example.org", [], "internal"),
        ("confidential", "ollama", "http://models:11434", [], "internal"),
        ("confidential", "ollama", "http://models:11434", ALLOW, "confidential"),
        ("confidential", "ollama", "http://MODELS.:11434", ALLOW, "confidential"),
        ("confidential", "ollama", "http://ollama.internal", ALLOW, "confidential"),
        ("confidential", "ollama", "http://evilmodels", ALLOW, "internal"),
        ("confidential", "ollama", "http://models.evil.org", ALLOW, "internal"),
        ("confidential", "ollama", "http://xollama.internal", ALLOW, "internal"),
        ("confidential", "ollama", "http://localhost.evil.org", [], "internal"),
        ("confidential", "ollama", "http://notlocalhost", [], "internal"),
        ("confidential", "ollama", "http://user@models.evil.org:80@localhost", [], "confidential"),
        ("confidential", "ollama", "http://10.0.0.5:11434", [], "internal"),
        ("confidential", "ollama", "http://169.254.169.254", [], "internal"),
        ("confidential", "ollama", "http://bücher.example", [], "internal"),
        ("confidential", "ollama", "http://xn--bcher-kva.example", [], "internal"),
        ("confidential", "ollama", "http://ｌocalhost", [], "internal"),
        ("confidential", "ollama", None, [], "internal"),
        ("confidential", "ollama", "", [], "internal"),
        ("confidential", "ollama", "not a url", [], "internal"),
        ("confidential", "ollama", "http://[::1", [], "internal"),
        ("internal", "lunaroute", "http://127.0.0.1:9", [], "internal"),
        ("confidential", "lunaroute", "http://127.0.0.1:9", [], "internal"),
        ("public", "ollama", "http://models.example.org", [], "public"),
        ("public", "ollama", "http://127.0.0.1", [], "public"),
        ("public", "lunaroute", None, [], "public"),
    ],
)
def test_effective_clearance_table(declared, provider, url, allow, expected):
    assert effective_clearance(declared, provider, url, allow) == expected


def test_host_by_name_boundaries():
    assert host_is_local_by_name("::1", [])
    assert host_is_local_by_name("[::1]", [])
    assert not host_is_local_by_name("", ["models"])
    assert not host_is_local_by_name("models", [""])
    assert not host_is_local_by_name("127.0.0.1%lo", [])
    assert host_of("http://u:p@Host.Example:8080/x") == "host.example"
    assert host_of(None) is None


@pytest.mark.parametrize(
    ("addr", "expected"),
    [
        ("127.0.0.1", "loopback"),
        ("127.255.255.255", "loopback"),
        ("::1", "loopback"),
        ("::ffff:127.0.0.1", "loopback"),
        ("10.0.0.5", "private"),
        ("172.16.0.1", "private"),
        ("172.31.255.255", "private"),
        ("172.32.0.1", "public"),
        ("192.168.1.2", "private"),
        ("fd00::1", "private"),
        ("::ffff:10.0.0.5", "private"),
        ("::ffff:93.184.216.34", "public"),
        ("::ffff:169.254.169.254", "link-local"),
        ("169.254.169.254", "link-local"),
        ("fe80::1", "link-local"),
        ("0.0.0.0", "public"),
        ("224.0.0.1", "public"),
        ("93.184.216.34", "public"),
        ("2001:db8::1", "public"),
        ("not-an-ip", None),
        ("", None),
    ],
)
def test_classify_address(addr, expected):
    assert classify_address(addr) == expected


def test_addresses_are_local_table():
    allow = ["models"]
    for addr in ("127.0.0.1", "127.255.0.1", "::1", "::ffff:127.0.0.1"):
        assert addresses_are_local("anything", [addr], [])
        assert addresses_are_local("models", [addr], allow)
    for addr in ("10.0.0.5", "172.18.0.3", "192.168.1.2", "fd00::1"):
        assert addresses_are_local("models", [addr], allow)
        assert addresses_are_local("MODELS.", [addr], allow)
        assert not addresses_are_local("other", [addr], allow)
        assert not addresses_are_local("localhost", [addr], allow)
        assert not addresses_are_local("models", [addr], [])
    for addr in ("169.254.169.254", "fe80::1", "0.0.0.0", "224.0.0.1", "93.184.216.34", "2001:db8::1"):
        assert not addresses_are_local("models", [addr], allow)
        assert not addresses_are_local("localhost", [addr], allow)
    assert not addresses_are_local("localhost", ["127.0.0.1", "93.184.216.34"], allow)
    assert not addresses_are_local("models", ["10.0.0.5", "93.184.216.34"], allow)
    assert not addresses_are_local("models", ["10.0.0.5", "169.254.169.254"], allow)
    assert addresses_are_local("models", ["10.0.0.5", "127.0.0.1"], allow)
    assert not addresses_are_local("localhost", [], allow)
    assert not addresses_are_local("localhost", ["garbage"], allow)
    assert not addresses_are_local("localhost", ["127.0.0.1", "garbage"], allow)
