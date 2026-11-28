"""URL and address policy: which URLs and which resolved addresses may be fetched.

Pure functions, standard library only, no I/O. The rule is an allow rule: an address passes only if it is globally
routable once any embedded IPv4 address has been unwrapped; the explicit deny list only tightens it.
"""

from __future__ import annotations

import ipaddress
import socket
from collections.abc import Iterable
from dataclasses import dataclass
from urllib.parse import quote, urlsplit

REASONS = frozenset({"invalid_url", "scheme_refused", "port_refused", "non_canonical_ip", "address_refused"})

DEFAULT_PORTS = {"http": 80, "https": 443}

_DENY_V4 = tuple(
    ipaddress.IPv4Network(net)
    for net in (
        "0.0.0.0/8",
        "100.64.0.0/10",
        "192.0.0.0/24",
        "198.18.0.0/15",
        "240.0.0.0/4",
        "255.255.255.255/32",
    )
)
_DENY_V6 = tuple(
    ipaddress.IPv6Network(net)
    for net in (
        "2001::/32",
        "2001:db8::/32",
        "fec0::/10",
        "::/128",
        "::1/128",
        "fe80::/10",
        "fc00::/7",
    )
)
_NAT64 = ipaddress.IPv6Network("64:ff9b::/96")
_SIIT = ipaddress.IPv6Network("::ffff:0:0:0/96")
_COMPATIBLE = ipaddress.IPv6Network("::/96")
_SIXTOFOUR = ipaddress.IPv6Network("2002::/16")

_MAX_HOST_LENGTH = 253


class AddressRefused(Exception):
    """A URL or an address is not allowed to be fetched. ``str()`` is the reason only."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason

    def __str__(self) -> str:
        return self.reason


@dataclass(frozen=True)
class Target:
    """A checked URL. ``host`` is IDNA ASCII, lower case, without trailing dot and, for an IPv6 literal, without
    brackets (add them for a Host header or a URL). ``ip_literal`` is the canonical address when the host is an IP
    literal, else None. ``url`` is the normalised URL (no fragment, default port omitted)."""

    scheme: str
    host: str
    port: int
    ip_literal: str | None
    request_target: str
    url: str


def _embedded_v4(ip: ipaddress.IPv6Address) -> ipaddress.IPv4Address | None:
    if ip.ipv4_mapped is not None:
        return ip.ipv4_mapped
    value = int(ip)
    if ip in _NAT64 or ip in _SIIT:
        return ipaddress.IPv4Address(value & 0xFFFFFFFF)
    if ip in _SIXTOFOUR:
        return ipaddress.IPv4Address((value >> 80) & 0xFFFFFFFF)
    if ip in _COMPATIBLE and value > 1:
        return ipaddress.IPv4Address(value & 0xFFFFFFFF)
    return None


def check_address(address: str) -> None:
    """Raise AddressRefused('address_refused') unless ``address`` is a globally routable IP address."""
    if not isinstance(address, str) or "%" in address:
        raise AddressRefused("address_refused")
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        raise AddressRefused("address_refused") from None
    if isinstance(ip, ipaddress.IPv6Address):
        embedded = _embedded_v4(ip)
        if embedded is not None:
            ip = embedded
    deny = _DENY_V4 if isinstance(ip, ipaddress.IPv4Address) else _DENY_V6
    if ip.is_multicast or not ip.is_global or any(ip in net for net in deny):
        raise AddressRefused("address_refused")


def is_allowed_address(address: str) -> bool:
    """True if ``check_address`` accepts ``address``; False instead of raising."""
    try:
        check_address(address)
    except AddressRefused:
        return False
    return True


def check_all_addresses(addresses: Iterable[str]) -> None:
    """Raise AddressRefused('address_refused') unless the answer is non-empty and EVERY address passes
    ``check_address``: one refused address refuses the whole answer."""
    answer = list(addresses)
    if not answer:
        raise AddressRefused("address_refused")
    for address in answer:
        check_address(address)


def _split_host_port(netloc: str) -> tuple[str, str | None]:
    if netloc.startswith("["):
        end = netloc.find("]")
        if end < 0:
            raise AddressRefused("invalid_url")
        host, rest = netloc[: end + 1], netloc[end + 1 :]
        if rest == "":
            return host, None
        if rest.startswith(":"):
            return host, rest[1:]
        raise AddressRefused("invalid_url")
    if netloc.count(":") > 1:
        raise AddressRefused("invalid_url")
    host, sep, port = netloc.partition(":")
    return host, (port if sep else None)


def _ascii_host(host: str) -> str:
    if host.endswith("."):
        host = host[:-1]
    if not host or host.startswith(".") or ".." in host:
        raise AddressRefused("invalid_url")
    try:
        ascii_host = host.encode("idna").decode("ascii").lower()
        ascii_host.encode("ascii").decode("idna")  # a malformed xn-- label fails here
    except (UnicodeError, ValueError):
        raise AddressRefused("invalid_url") from None
    if ascii_host.endswith("."):
        ascii_host = ascii_host[:-1]
    if not ascii_host or len(ascii_host) > _MAX_HOST_LENGTH:
        raise AddressRefused("invalid_url")
    return ascii_host


def check_url(url: str, allowed_ports: frozenset[int] = frozenset({80, 443})) -> Target:
    """Check a URL before any DNS lookup or socket; return the normalised Target or raise AddressRefused.

    Reasons: invalid_url (not text, control character, whitespace or backslash, user info, no host, malformed
    host/port, ``%`` or other forbidden character in the host, IDNA failure), scheme_refused (not http or https),
    port_refused (effective port not in ``allowed_ports``), non_canonical_ip (host is an encoded IPv4 form),
    address_refused (host is an IP literal that fails ``check_address``).
    """
    if not isinstance(url, str) or not url:
        raise AddressRefused("invalid_url")
    if any(ch.isspace() or ord(ch) < 0x20 or ord(ch) == 0x7F or ch == "\\" for ch in url):
        raise AddressRefused("invalid_url")
    try:
        parts = urlsplit(url)
    except ValueError:
        raise AddressRefused("invalid_url") from None
    scheme = parts.scheme
    if scheme not in DEFAULT_PORTS:
        raise AddressRefused("scheme_refused")
    netloc = parts.netloc
    if not netloc or "@" in netloc:
        raise AddressRefused("invalid_url")
    raw_host, raw_port = _split_host_port(netloc)
    if raw_port is None:
        port = DEFAULT_PORTS[scheme]
    else:
        if not (raw_port.isascii() and raw_port.isdigit() and len(raw_port) <= 5):
            raise AddressRefused("invalid_url")
        port = int(raw_port)
    if port not in allowed_ports:
        raise AddressRefused("port_refused")
    if "%" in raw_host:
        raise AddressRefused("invalid_url")

    ip_literal: str | None = None
    if raw_host.startswith("["):
        inner = raw_host[1:-1]
        try:
            ip6 = ipaddress.IPv6Address(inner)
        except ValueError:
            raise AddressRefused("invalid_url") from None
        check_address(inner)
        host = ip_literal = str(ip6)
    else:
        host = _ascii_host(raw_host)
        if any(ch not in "abcdefghijklmnopqrstuvwxyz0123456789-._" for ch in host):
            raise AddressRefused("invalid_url")
        try:
            ip4 = ipaddress.IPv4Address(host)
        except ValueError:
            try:
                socket.inet_aton(host)
            except OSError:
                pass
            else:
                raise AddressRefused("non_canonical_ip") from None
        else:
            check_address(host)
            ip_literal = str(ip4)

    path = quote(parts.path, safe="/%:@!$&'()*+,;=-._~") or "/"
    request_target = path + ("?" + quote(parts.query, safe="/%:@!$&'()*+,;=-._~?") if parts.query else "")
    netloc_out = f"[{host}]" if ip_literal and ":" in host else host
    if port != DEFAULT_PORTS[scheme]:
        netloc_out += f":{port}"
    return Target(
        scheme=scheme,
        host=host,
        port=port,
        ip_literal=ip_literal,
        request_target=request_target,
        url=f"{scheme}://{netloc_out}{request_target}",
    )
