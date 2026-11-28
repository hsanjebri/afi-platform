"""Locality rules: "local" is a property of the destination, never of a provider's name.

Pure computation, no I/O. Two checks use it:

- the policy gate, from configuration only (`effective_clearance`): a model declared above
  "internal" keeps that clearance only when the configured host is a loopback literal,
  `localhost`, or a name in the allow-list; otherwise it is capped at "internal";
- the HTTP client, on the addresses actually resolved (`addresses_are_local`), before connecting.

Anything empty, unparsable or unknown is not local (fail closed).
"""
import ipaddress
from collections.abc import Iterable
from typing import Literal
from urllib.parse import urlsplit

from kernel.data_levels import DATA_LEVELS, ModelClearance
from modules.inference.contract import LOCAL_PROVIDERS, Provider

AddressClass = Literal["loopback", "private", "link-local", "public"]

_PRIVATE_NETWORKS = (
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("fc00::/7"),
)
_LINK_LOCAL_NETWORKS = (ipaddress.ip_network("169.254.0.0/16"), ipaddress.ip_network("fe80::/10"))


def normalize_host(host: str) -> str:
    """Lower-case, no brackets, no trailing dot."""
    host = host.strip().lower()
    if host.startswith("[") and host.endswith("]"):
        host = host[1:-1]
    return host.rstrip(".")


def _parse_ip(text: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    if "%" in text:  # scoped addresses are not accepted
        return None
    try:
        ip = ipaddress.ip_address(text)
    except ValueError:
        return None
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        return ip.ipv4_mapped  # classified by the IPv4 address it carries
    return ip


def classify_address(address: str) -> AddressClass | None:
    """loopback, private (RFC 1918, fc00::/7), link-local, or public; None when not an address.

    Unspecified, multicast, reserved and documentation addresses are `public` (never local).
    """
    ip = _parse_ip(address)
    if ip is None:
        return None
    if ip.is_loopback:
        return "loopback"
    if any(ip in net for net in _PRIVATE_NETWORKS if net.version == ip.version):
        return "private"
    if any(ip in net for net in _LINK_LOCAL_NETWORKS if net.version == ip.version):
        return "link-local"
    return "public"


def _names(local_hosts: Iterable[str]) -> frozenset[str]:
    return frozenset(n for n in (normalize_host(h) for h in local_hosts) if n)


def host_is_local_by_name(host: str, local_hosts: Iterable[str]) -> bool:
    """True for a loopback IP literal, `localhost` (any case, trailing dot) or an allow-listed name.

    Exact match only: a name that contains or ends with an allowed name is not local.
    """
    name = normalize_host(host or "")
    if not name:
        return False
    if name == "localhost":
        return True
    if classify_address(name) == "loopback":
        return True
    return name in _names(local_hosts)


def host_of(base_url: str | None) -> str | None:
    """The host of a configured URL (no port, no user info), or None."""
    if not base_url or not base_url.strip():
        return None
    try:
        host = urlsplit(base_url.strip()).hostname
    except ValueError:
        return None
    return host or None


def destination_is_local(provider: Provider, base_url: str | None, local_hosts: Iterable[str]) -> bool:
    """True for the fake provider, or a local provider whose configured host is local by name; else False."""
    if provider == "fake":
        return True
    if provider not in LOCAL_PROVIDERS:
        return False
    host = host_of(base_url)
    return host is not None and host_is_local_by_name(host, local_hosts)


def effective_clearance(
    declared: ModelClearance,
    provider: Provider,
    base_url: str | None,
    local_hosts: Iterable[str],
) -> ModelClearance:
    """The clearance the gate enforces: declared only for a local destination, else <= internal."""
    internal: ModelClearance = "internal"
    capped: ModelClearance = declared if DATA_LEVELS.index(declared) <= DATA_LEVELS.index(internal) else internal
    return declared if destination_is_local(provider, base_url, local_hosts) else capped


def addresses_are_local(host: str, addresses: Iterable[str], local_hosts: Iterable[str]) -> bool:
    """On resolved addresses: all loopback, or, for an allow-listed host, all loopback or private.

    Link-local, unspecified, multicast and global addresses are never local; one bad address
    in the set refuses the whole set; an empty or unparsable set is not local.
    """
    classes = [classify_address(a) for a in addresses]
    if not classes or None in classes:
        return False
    if all(c == "loopback" for c in classes):
        return True
    if normalize_host(host or "") in _names(local_hosts):
        return all(c in ("loopback", "private") for c in classes)
    return False
