import ipaddress

import pytest

from app.services.performance.url_policy import UnsafeTarget, validate_target_url


def public_resolver(host: str, port: int):
    assert host == "example.com"
    assert port == 443
    return ["93.184.216.34"]


@pytest.mark.parametrize(
    "url",
    [
        "ftp://example.com",
        "//example.com/path",
        "http://user:pass@example.com",
        "http://127.0.0.1",
        "http://10.0.0.1",
        "http://169.254.169.254/latest/meta-data/",
        "http://[::1]/",
        "http://[fd00::1]/",
        "http://example.com\\@127.0.0.1/",
        "https://example.com:5432/",
    ],
)
def test_rejects_unsafe_or_malformed_urls(url):
    with pytest.raises(UnsafeTarget):
        validate_target_url(url, resolver=public_resolver)


def test_normalizes_public_https_url_and_removes_fragment():
    target = validate_target_url("HTTPS://Example.COM/path?q=1#section", public_resolver)
    assert target.url == "https://example.com/path?q=1"
    assert target.host == "example.com"
    assert target.port == 443
    assert target.addresses == (ipaddress.ip_address("93.184.216.34"),)


def test_all_dns_answers_must_be_public():
    def mixed_resolver(host, port):
        return ["93.184.216.34", "10.0.0.8"]

    with pytest.raises(UnsafeTarget, match="public IP"):
        validate_target_url("https://example.com", mixed_resolver)


def test_empty_dns_answer_is_rejected():
    with pytest.raises(UnsafeTarget, match="no addresses"):
        validate_target_url("https://example.com", lambda host, port: [])


def test_ipv6_literal_is_bracketed_when_normalized():
    target = validate_target_url("https://[2606:4700:4700::1111]:443/a")
    assert target.url == "https://[2606:4700:4700::1111]/a"
