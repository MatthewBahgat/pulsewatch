"""Input-side URL checks for user supplied audit targets.

This rejects obvious unsafe targets before they enter the job queue. It is not an
SSRF security boundary: workers must enforce destination policy at connection time.
"""

from __future__ import annotations

import ipaddress
import re
import socket
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from urllib.parse import SplitResult, urlsplit, urlunsplit

Address = ipaddress.IPv4Address | ipaddress.IPv6Address
Resolver = Callable[[str, int], Iterable[str | Address]]


class UnsafeTarget(ValueError):
    """Raised when a target URL is malformed or resolves to a non-public address."""


@dataclass(frozen=True)
class ValidatedTarget:
    url: str
    host: str
    port: int
    addresses: tuple[Address, ...]


def _system_resolver(host: str, port: int) -> Iterable[str]:
    try:
        return {item[4][0] for item in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)}
    except OSError as exc:
        raise UnsafeTarget("The target hostname could not be resolved") from exc


def _canonical_host(host: str) -> str:
    # URL parsers may return a bracket-stripped IPv6 literal or a Unicode hostname.
    try:
        return ipaddress.ip_address(host).compressed
    except ValueError:
        try:
            canonical = host.rstrip(".").encode("idna").decode("ascii").lower()
        except UnicodeError as exc:
            raise UnsafeTarget("The target hostname is invalid") from exc
        if not canonical or len(canonical) > 253:
            raise UnsafeTarget("The target hostname is invalid") from None
        labels = canonical.split(".")
        if any(
            not label
            or len(label) > 63
            or re.fullmatch(r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?", label) is None
            for label in labels
        ):
            raise UnsafeTarget("The target hostname is invalid") from None
        return canonical


def _parse_url(value: str) -> tuple[SplitResult, str, int]:
    if not isinstance(value, str) or not value or value != value.strip():
        raise UnsafeTarget("Provide a valid absolute HTTP or HTTPS URL")
    if any(ord(char) < 32 or char == "\\" for char in value):
        raise UnsafeTarget("The target URL contains invalid characters")
    try:
        parsed = urlsplit(value)
        port = parsed.port
    except ValueError as exc:
        raise UnsafeTarget("The target URL is malformed") from exc
    scheme = parsed.scheme.lower()
    if scheme not in {"http", "https"}:
        raise UnsafeTarget("Only HTTP and HTTPS URLs are allowed")
    if not parsed.netloc or not parsed.hostname:
        raise UnsafeTarget("Provide a valid absolute HTTP or HTTPS URL")
    if parsed.username is not None or parsed.password is not None:
        raise UnsafeTarget("Credentials in target URLs are not allowed")
    host = _canonical_host(parsed.hostname)
    effective_port = port or (443 if scheme == "https" else 80)
    if effective_port < 1:
        raise UnsafeTarget("The target port is invalid")
    if effective_port not in {80, 443}:
        raise UnsafeTarget("Only standard HTTP and HTTPS ports are allowed")
    return parsed, host, effective_port


def validate_target_url(value: str, resolver: Resolver = _system_resolver) -> ValidatedTarget:
    """Normalize a URL and reject it if any resolved destination is non-public.

    The resolver is injectable so tests can exercise private, mixed, and rebinding
    responses without relying on public DNS.
    """
    parsed, host, port = _parse_url(value)
    try:
        literal = ipaddress.ip_address(host)
        raw_addresses: Iterable[str | Address] = (literal,)
    except ValueError:
        raw_addresses = resolver(host, port)

    addresses: set[Address] = set()
    try:
        for raw_address in raw_addresses:
            address = ipaddress.ip_address(raw_address)
            if not address.is_global:
                raise UnsafeTarget("The target must resolve only to public IP addresses")
            addresses.add(address)
    except UnsafeTarget:
        raise
    except (ValueError, TypeError) as exc:
        raise UnsafeTarget("The target hostname returned an invalid address") from exc
    if not addresses:
        raise UnsafeTarget("The target hostname returned no addresses")

    scheme = parsed.scheme.lower()
    netloc_host = f"[{host}]" if ":" in host else host
    default_port = 443 if scheme == "https" else 80
    netloc = netloc_host if port == default_port else f"{netloc_host}:{port}"
    normalized = urlunsplit((scheme, netloc, parsed.path or "/", parsed.query, ""))
    return ValidatedTarget(normalized, host, port, tuple(sorted(addresses, key=int)))
