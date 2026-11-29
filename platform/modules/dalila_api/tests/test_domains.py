"""The domain check: exact host, normalisation, no misleading suffix, origin-less keys and `null`."""
import pytest

from modules.dalila_api import domains
from modules.identity.contract import IntegratorPolicy


def policy(hosts=("afi.tn",), *, allow_no_origin=False):
    return IntegratorPolicy(domains=list(hosts), allow_no_origin=allow_no_origin)


@pytest.mark.parametrize("origin", [
    "https://afi.tn", "http://afi.tn", "https://AFI.TN", "https://afi.tn:8443", "https://afi.tn.",
    "https://afi.tn/",
])
def test_the_exact_host_is_accepted_after_normalisation(origin):
    assert domains.check(policy(), origin) is None


@pytest.mark.parametrize("origin", [
    "https://evil-afi.tn", "https://afi.tn.evil.com", "https://afi.tn@evil.example", "https://evil.example",
    "https://afi.tn/../evil", "chrome-extension://afi.tn",
])
def test_deceptive_or_other_origins_are_refused(origin):
    assert domains.check(policy(), origin) == "wrong_domain"


def test_absent_origin_is_refused_unless_the_policy_allows_it():
    assert domains.check(policy(), None) == "missing_origin"
    assert domains.check(policy(), "") == "missing_origin"
    assert domains.check(policy(allow_no_origin=True), None) is None


@pytest.mark.parametrize("origin", ["null", "Null", "*"])
def test_an_opaque_origin_is_always_refused(origin):
    assert domains.check(policy(allow_no_origin=True), origin) == "wrong_domain"


def test_the_twentieth_domain_is_accepted():
    hosts = [f"site{i}.example" for i in range(20)]
    assert domains.check(policy(hosts), "https://site19.example") is None
    assert domains.check(policy(hosts), "https://site20.example") == "wrong_domain"
