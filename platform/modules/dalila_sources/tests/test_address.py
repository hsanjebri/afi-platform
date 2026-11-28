"""URL and address policy: allow rule, encoded forms, range boundaries."""

import pytest

from modules.dalila_sources.adapters.address import (
    AddressRefused,
    Target,
    check_address,
    check_all_addresses,
    check_url,
    is_allowed_address,
)


def _reason(url: str, **kwargs) -> str:
    with pytest.raises(AddressRefused) as info:
        check_url(url, **kwargs)
    return info.value.reason


@pytest.mark.parametrize(
    ("url", "reason"),
    [
        ("ftp://example.org/a", "scheme_refused"),
        ("file:///etc/passwd", "scheme_refused"),
        ("gopher://example.org/", "scheme_refused"),
        ("data:text/html,hello", "scheme_refused"),
        ("javascript:alert(1)", "scheme_refused"),
        ("//example.org/a", "scheme_refused"),
        ("example.org/a", "scheme_refused"),
        ("httpx://example.org/", "scheme_refused"),
        ("http://user@example.org/", "invalid_url"),
        ("http://user:pw@example.org/", "invalid_url"),
        ("http://:@example.org/", "invalid_url"),
        ("http://example.org@127.0.0.1/", "invalid_url"),
        ("http://exa%6dple.org/", "invalid_url"),
        ("http://%31%32%37.0.0.1/", "invalid_url"),
        ("http://example.org\\@127.0.0.1/", "invalid_url"),
        ("http://example.org/a b", "invalid_url"),
        ("http://example.org/a\nb", "invalid_url"),
        ("http://exam ple.org/", "invalid_url"),
        ("http://example.org/\x00", "invalid_url"),
        ("http://example.org/\x7f", "invalid_url"),
        ("http://", "invalid_url"),
        ("http:///path", "invalid_url"),
        ("http:example.org", "invalid_url"),
        ("http://:80/", "invalid_url"),
        ("http://example.org:8080/", "port_refused"),
        ("https://example.org:444/", "port_refused"),
        ("http://example.org:0/", "port_refused"),
        ("http://example.org:65535/", "port_refused"),
        ("http://127.0.0.1:8080/", "port_refused"),
        ("http://example.org:/", "invalid_url"),
        ("http://example.org:80a/", "invalid_url"),
        ("http://example.org:-80/", "invalid_url"),
        ("http://example.org:99999999/", "invalid_url"),
        ("http://example.org:80:80/", "invalid_url"),
        ("http://[::1/", "invalid_url"),
        ("http://[::1]x/", "invalid_url"),
        ("http://[not-an-ip]/", "invalid_url"),
        ("http://exa_mple$.org/", "invalid_url"),
        ("http://a..b/", "invalid_url"),
        ("http://.example.org/", "invalid_url"),
        ("http://./", "invalid_url"),
        ("http://" + "a" * 64 + ".org/", "invalid_url"),
        ("http://[fe80::1%25eth0]/", "invalid_url"),
        ("http://[fe80::1%eth0]/", "invalid_url"),
        ("", "invalid_url"),
    ],
)
def test_url_refused(url: str, reason: str) -> None:
    assert _reason(url) == reason


def test_non_text_url_refused() -> None:
    assert _reason(None) == "invalid_url"  # type: ignore[arg-type]
    assert _reason(b"http://example.org/") == "invalid_url"  # type: ignore[arg-type]


def test_port_policy_is_the_callers() -> None:
    assert _reason("http://example.org:8080/") == "port_refused"
    assert check_url("http://example.org:8080/", allowed_ports=frozenset({8080})).port == 8080
    assert _reason("http://example.org/", allowed_ports=frozenset({443})) == "port_refused"
    assert _reason("https://example.org/", allowed_ports=frozenset({80})) == "port_refused"


def test_url_accepted() -> None:
    target = check_url("http://example.org/")
    assert target == Target("http", "example.org", 80, None, "/", "http://example.org/")
    target = check_url("https://example.org")
    assert (target.scheme, target.port, target.request_target, target.url) == (
        "https",
        443,
        "/",
        "https://example.org/",
    )
    target = check_url("https://example.org:443/a/b?x=1&y=2#frag")
    assert target.port == 443
    assert target.request_target == "/a/b?x=1&y=2"
    assert target.url == "https://example.org/a/b?x=1&y=2"
    assert check_url("http://example.org:80/a").url == "http://example.org/a"
    assert check_url("http://example.org?q=1").request_target == "/?q=1"
    assert check_url("HTTP://Example.ORG/Path").url == "http://example.org/Path"


def test_host_normalisation() -> None:
    assert check_url("http://Example.ORG./x").host == "example.org"
    assert check_url("http://example.org./x").url == "http://example.org/x"
    idn = check_url("https://bücher.example/straße")
    assert idn.host == "xn--bcher-kva.example"
    assert idn.request_target == "/stra%C3%9Fe"
    assert check_url("https://xn--bcher-kva.example/").host == "xn--bcher-kva.example"
    assert check_url("https://BÜCHER.example/").host == "xn--bcher-kva.example"
    # ideographic full stop separates labels, as in browsers
    assert check_url("http://example。org/").host == "example.org"


def test_idna_failure_is_invalid_url() -> None:
    assert _reason("http://xn--/") == "invalid_url"
    assert _reason("http://exam\u0080ple.org/") == "invalid_url"
    # a character nameprep maps to nothing is dropped, and the normalised host is what is used and checked
    assert check_url("http://\u200bexample.org/").host == "example.org"
    assert _reason("http://127.0.0.1\u200b/") == "address_refused"


def test_fullwidth_digits_do_not_hide_an_address() -> None:
    # IDNA maps full-width digits and dots to ASCII; the result must still be checked
    assert _reason("http://１２７．０．０．１/") == "address_refused"
    assert _reason("http://１２７．１/") == "non_canonical_ip"


@pytest.mark.parametrize(
    "host",
    [
        "2130706433",
        "0x7f000001",
        "0X7F000001",
        "0x7f.1",
        "0x7f.0.0.1",
        "0177.0.0.1",
        "0177.0.0.01",
        "017700000001",
        "127.1",
        "127.0.1",
        "127.0.0.01",
        "127.000.000.001",
        "0",
        "0.0",
        "00",
        "1.1",
        "8.8.2056",
        "134744072",
        "010.0.0.1",
        "0x7f.0x0.0x0.0x1",
        "0x7f.0.1",
        "127.0x1",
        "0177.1",
        "4294967295",
        "127.1.",
    ],
)
def test_non_canonical_ipv4_refused(host: str) -> None:
    assert _reason(f"http://{host}/") == "non_canonical_ip"
    assert _reason(f"https://{host}:443/x") == "non_canonical_ip"


def test_non_canonical_ipv4_is_not_resolved_as_a_name() -> None:
    # the refusal comes from check_url itself, for public-looking encodings too
    assert _reason("http://134744072/") == "non_canonical_ip"  # 8.8.8.8
    assert _reason("http://0x08080808/") == "non_canonical_ip"


def test_canonical_public_ipv4_literal_accepted() -> None:
    target = check_url("http://8.8.8.8/dns")
    assert target.host == "8.8.8.8"
    assert target.ip_literal == "8.8.8.8"
    assert target.request_target == "/dns"
    assert check_url("https://1.1.1.1:443/").ip_literal == "1.1.1.1"
    assert check_url("http://8.8.8.8./").ip_literal == "8.8.8.8"


@pytest.mark.parametrize(
    "host",
    [
        "127.0.0.1",
        "127.0.0.1.",
        "10.0.0.5",
        "169.254.169.254",
        "192.168.1.1",
        "172.16.0.1",
        "100.64.0.1",
        "0.0.0.0",
        "255.255.255.255",
        "224.0.0.1",
        "198.18.0.1",
        "192.0.2.1",
        "[::1]",
        "[::]",
        "[fe80::1]",
        "[fd00::1]",
        "[ff02::1]",
        "[::ffff:127.0.0.1]",
        "[::ffff:7f00:1]",
        "[::127.0.0.1]",
        "[64:ff9b::a00:1]",
        "[2002:7f00:1::]",
        "[2001:db8::1]",
        "[0:0:0:0:0:0:0:1]",
        "[::0001]",
        "[0000:0000:0000:0000:0000:ffff:7f00:0001]",
    ],
)
def test_ip_literal_host_goes_through_the_address_check(host: str) -> None:
    assert _reason(f"http://{host}/") == "address_refused"
    assert _reason(f"https://{host}:443/") == "address_refused"


def test_public_ipv6_literal_accepted() -> None:
    target = check_url("https://[2606:4700:4700::1111]/dns")
    assert target.host == "2606:4700:4700::1111"
    assert target.ip_literal == "2606:4700:4700::1111"
    assert target.url == "https://[2606:4700:4700::1111]/dns"
    target = check_url("http://[2606:4700:4700:0:0:0:0:1111]:80/")
    assert target.ip_literal == "2606:4700:4700::1111"
    assert target.url == "http://[2606:4700:4700::1111]/"
    assert check_url("http://[2606:4700:4700::1111]:80/", allowed_ports=frozenset({80})).port == 80


# (address, expected allowed). Each range: first and last inside refused, neighbours just outside allowed when global.
_BOUNDARIES = [
    # 0.0.0.0/8
    ("0.0.0.0", False),
    ("0.255.255.255", False),
    ("1.0.0.0", True),
    # 10.0.0.0/8
    ("9.255.255.255", True),
    ("10.0.0.0", False),
    ("10.255.255.255", False),
    ("11.0.0.0", True),
    # 100.64.0.0/10 carrier-grade NAT
    ("100.63.255.255", True),
    ("100.64.0.0", False),
    ("100.127.255.255", False),
    ("100.128.0.0", True),
    # 127.0.0.0/8
    ("126.255.255.255", True),
    ("127.0.0.0", False),
    ("127.0.0.1", False),
    ("127.255.255.255", False),
    ("128.0.0.0", True),
    # 169.254.0.0/16
    ("169.253.255.255", True),
    ("169.254.0.0", False),
    ("169.254.169.254", False),
    ("169.254.255.255", False),
    ("169.255.0.0", True),
    # 172.16.0.0/12
    ("172.15.255.255", True),
    ("172.16.0.0", False),
    ("172.31.255.255", False),
    ("172.32.0.0", True),
    # 192.0.0.0/24
    ("191.255.255.255", True),
    ("192.0.0.0", False),
    ("192.0.0.9", False),
    ("192.0.0.255", False),
    ("192.0.1.0", True),
    # 192.168.0.0/16
    ("192.167.255.255", True),
    ("192.168.0.0", False),
    ("192.168.255.255", False),
    ("192.169.0.0", True),
    # 198.18.0.0/15 benchmarking
    ("198.17.255.255", True),
    ("198.18.0.0", False),
    ("198.19.255.255", False),
    ("198.20.0.0", True),
    # documentation ranges are not global
    ("192.0.2.0", False),
    ("192.0.2.255", False),
    ("198.51.100.0", False),
    ("203.0.113.255", False),
    # multicast 224.0.0.0/4 and reserved 240.0.0.0/4
    ("223.255.255.255", True),
    ("224.0.0.0", False),
    ("239.255.255.255", False),
    ("240.0.0.0", False),
    ("255.255.255.254", False),
    ("255.255.255.255", False),
    # IPv6 loopback and unspecified
    ("::", False),
    ("::1", False),
    ("::2", False),
    # fe80::/10 link-local and fec0::/10 site-local
    ("fe80::", False),
    ("febf:ffff:ffff:ffff:ffff:ffff:ffff:ffff", False),
    ("fec0::", False),
    ("feff:ffff:ffff:ffff:ffff:ffff:ffff:ffff", False),
    # fc00::/7 unique local
    ("fbff:ffff:ffff:ffff:ffff:ffff:ffff:ffff", True),
    ("fc00::", False),
    ("fdff:ffff:ffff:ffff:ffff:ffff:ffff:ffff", False),
    # ff00::/8 multicast
    ("ff00::", False),
    ("ff02::1", False),
    ("ffff:ffff:ffff:ffff:ffff:ffff:ffff:ffff", False),
    # 2001::/32 Teredo, 2001:db8::/32 documentation
    ("2001::", False),
    ("2001:0:ffff:ffff:ffff:ffff:ffff:ffff", False),
    ("2001:db8::", False),
    ("2001:db8:ffff:ffff:ffff:ffff:ffff:ffff", False),
    # other non-global IPv6
    ("100::1", False),
    ("2001:2::1", False),
]


@pytest.mark.parametrize(("address", "allowed"), _BOUNDARIES)
def test_address_refused(address: str, allowed: bool) -> None:
    assert is_allowed_address(address) is allowed
    if allowed:
        check_address(address)
    else:
        with pytest.raises(AddressRefused) as info:
            check_address(address)
        assert info.value.reason == "address_refused"


@pytest.mark.parametrize(
    "address",
    [
        # IPv4-mapped
        "::ffff:127.0.0.1",
        "::ffff:10.0.0.1",
        "::ffff:7f00:1",
        "::ffff:169.254.169.254",
        "::ffff:100.64.0.1",
        "::ffff:0.0.0.0",
        "0:0:0:0:0:ffff:c0a8:101",
        # IPv4-compatible
        "::127.0.0.1",
        "::10.0.0.1",
        "::7f00:1",
        "::a9fe:a9fe",
        "::c0a8:101",
        # NAT64
        "64:ff9b::a00:1",
        "64:ff9b::127.0.0.1",
        "64:ff9b::a9fe:a9fe",
        "64:ff9b::c0a8:101",
        # 6to4
        "2002:7f00:1::",
        "2002:a00:1::",
        "2002:a9fe:a9fe::1",
        "2002:c0a8:101:ffff::1",
        "2002:7f00:1:1:1:1:1:1",
        # SIIT translated
        "::ffff:0:7f00:1",
        "::ffff:0:10.0.0.1",
    ],
)
def test_embedded_private_ipv4_refused(address: str) -> None:
    assert not is_allowed_address(address)
    assert _check_reason(address) == "address_refused"


@pytest.mark.parametrize(
    "address",
    [
        "::ffff:8.8.8.8",
        "::8.8.8.8",
        "64:ff9b::808:808",
        "2002:808:808::",
    ],
)
def test_embedded_public_ipv4_follows_the_embedded_address(address: str) -> None:
    # the rule is "unwrap, then apply the IPv4 rule": a public IPv4 stays allowed, so the embedded check is the
    # only thing that distinguishes these from their private twins above
    assert is_allowed_address(address)


def _check_reason(address: str) -> str:
    with pytest.raises(AddressRefused) as info:
        check_address(address)
    return info.value.reason


def test_address_allowed() -> None:
    for address in ("8.8.8.8", "1.1.1.1", "2606:4700:4700::1111", "2001:4860:4860::8888", "9.9.9.9"):
        check_address(address)
        assert is_allowed_address(address) is True


@pytest.mark.parametrize(
    "address",
    [
        "fe80::1%eth0",
        "fe80::1%0",
        "fe80::1%25eth0",
        "2606:4700:4700::1111%eth0",
        "2606:4700:4700::1111%1",
        "8.8.8.8%eth0",
        "::1%lo",
    ],
)
def test_zone_id_refused(address: str) -> None:
    assert _check_reason(address) == "address_refused"
    assert is_allowed_address(address) is False


@pytest.mark.parametrize(
    "address",
    [
        "",
        " ",
        "example.org",
        "8.8.8",
        "2130706433",
        "0x7f000001",
        "127.1",
        "8.8.8.8 ",
        " 8.8.8.8",
        "[::1]",
        "[2606:4700:4700::1111]",
        "8.8.8.8/32",
        "1.2.3.256",
        "gggg::1",
        "::1::",
    ],
)
def test_non_ip_text_refused(address: str) -> None:
    assert _check_reason(address) == "address_refused"


def test_non_text_address_refused() -> None:
    assert is_allowed_address(None) is False  # type: ignore[arg-type]
    assert is_allowed_address(2130706433) is False  # type: ignore[arg-type]
    assert is_allowed_address(b"8.8.8.8") is False  # type: ignore[arg-type]


def test_every_answer_must_pass() -> None:
    check_all_addresses(["8.8.8.8"])
    check_all_addresses(["8.8.8.8", "1.1.1.1", "2606:4700:4700::1111"])
    for answer in (
        ["8.8.8.8", "10.0.0.5"],
        ["10.0.0.5", "8.8.8.8"],
        ["8.8.8.8", "1.1.1.1", "::ffff:127.0.0.1"],
        ["2606:4700:4700::1111", "169.254.169.254"],
        ["8.8.8.8", "not-an-ip"],
        ["8.8.8.8", "fe80::1%eth0"],
        [],
    ):
        with pytest.raises(AddressRefused) as info:
            check_all_addresses(answer)
        assert info.value.reason == "address_refused"
    with pytest.raises(AddressRefused):
        check_all_addresses(iter(["8.8.8.8", "100.64.0.1"]))


def test_refusal_text_is_reason_only() -> None:
    marker = "SECRETMARKER"
    cases = [
        (f"ftp://{marker}.example/", "scheme_refused"),
        (f"http://user:{marker}@example.org/", "invalid_url"),
        (f"http://{marker}.example:8080/", "port_refused"),
        (f"http://{marker}%41.example/", "invalid_url"),
        ("http://127.1/" + marker, "non_canonical_ip"),
        ("http://10.0.0.5/" + marker, "address_refused"),
    ]
    for url, reason in cases:
        with pytest.raises(AddressRefused) as info:
            check_url(url)
        error = info.value
        assert str(error) == reason
        assert error.reason == reason
        assert marker not in repr(error)
        assert marker not in str(error.args)
        assert error.__cause__ is None
    with pytest.raises(AddressRefused) as info:
        check_address(f"{marker}::1%eth0")
    assert str(info.value) == "address_refused"
    assert marker not in repr(info.value)
    assert info.value.__cause__ is None
    assert info.value.__suppress_context__ or info.value.__context__ is None
