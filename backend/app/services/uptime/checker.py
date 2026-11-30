"""Bounded HTTP uptime checks with connection-time public-IP enforcement."""

from __future__ import annotations

import asyncio
import ipaddress
import socket
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from urllib.parse import urljoin

import aiohttp
from aiohttp.abc import AbstractResolver
from aiohttp.resolver import ResolveResult

from app.services.performance.url_policy import UnsafeTarget, validate_target_url

MAX_REDIRECTS = 5
MAX_RESPONSE_BYTES = 1_048_576
USER_AGENT = "PulseWatch-Uptime/0.1"


class BlockedDestinationError(OSError):
    """DNS resolution produced at least one destination that is not public."""


class ResponseTooLargeError(Exception):
    """The target exceeded the bounded response-body size."""


@dataclass(frozen=True)
class UptimeResult:
    checked_at: datetime
    is_up: bool
    status_code: int | None
    response_time_ms: int | None
    dns_time_ms: int | None
    ttfb_ms: int | None
    redirect_count: int
    final_url: str | None
    error_type: str | None
    error_message: str | None


class PublicOnlyResolver(AbstractResolver):
    """Resolve at connect time and reject the entire answer set if any IP is unsafe."""

    def __init__(self) -> None:
        self.elapsed_ms = 0

    async def resolve(
        self,
        host: str,
        port: int = 0,
        family: int = socket.AF_UNSPEC,
    ) -> list[ResolveResult]:
        started = time.perf_counter()
        loop = asyncio.get_running_loop()
        try:
            records = await loop.getaddrinfo(host, port, family=family, type=socket.SOCK_STREAM)
        except OSError as exc:
            raise OSError("DNS resolution failed") from exc
        finally:
            self.elapsed_ms += round((time.perf_counter() - started) * 1000)

        results: list[ResolveResult] = []
        seen: set[tuple[int, str]] = set()
        for record_family, _type, proto, _canonname, sockaddr in records:
            address = ipaddress.ip_address(sockaddr[0])
            if not address.is_global:
                raise BlockedDestinationError("DNS resolved to a non-public destination")
            key = (record_family, address.compressed)
            if key in seen:
                continue
            seen.add(key)
            results.append(
                {
                    "hostname": host,
                    "host": address.compressed,
                    "port": port,
                    "family": record_family,
                    "proto": proto,
                    "flags": socket.AI_NUMERICHOST,
                }
            )
        if not results:
            raise OSError("DNS resolution returned no addresses")
        return results

    async def close(self) -> None:
        return None


def _failure(
    checked_at: datetime,
    started: float,
    kind: str,
    message: str,
    *,
    resolver: PublicOnlyResolver | None = None,
    status_code: int | None = None,
    redirects: int = 0,
    final_url: str | None = None,
    ttfb_ms: int | None = None,
) -> UptimeResult:
    return UptimeResult(
        checked_at=checked_at,
        is_up=False,
        status_code=status_code,
        response_time_ms=round((time.perf_counter() - started) * 1000),
        dns_time_ms=resolver.elapsed_ms if resolver else None,
        ttfb_ms=ttfb_ms,
        redirect_count=redirects,
        final_url=final_url,
        error_type=kind,
        error_message=message,
    )


async def check_url(
    url: str,
    *,
    expected_status_codes: list[int],
    expected_content: str | None = None,
    timeout_seconds: int = 10,
) -> UptimeResult:
    """Check a URL without following an unvalidated redirect or trusting stale DNS."""
    checked_at = datetime.now(UTC)
    started = time.perf_counter()
    resolver = PublicOnlyResolver()
    current_url = url
    redirects = 0
    final_url: str | None = None
    status_code: int | None = None
    ttfb_ms: int | None = None
    dns_started = time.perf_counter()
    try:
        target = await asyncio.to_thread(validate_target_url, current_url)
        dns_validation_ms = round((time.perf_counter() - dns_started) * 1000)
    except UnsafeTarget as exc:
        kind = "dns_error" if "could not be resolved" in str(exc).lower() else "policy_error"
        return _failure(checked_at, started, kind, str(exc))

    connector = aiohttp.TCPConnector(
        resolver=resolver,
        use_dns_cache=False,
        enable_cleanup_closed=True,
        limit=1,
    )
    timeout = aiohttp.ClientTimeout(
        total=timeout_seconds,
        connect=min(timeout_seconds, 5),
        sock_connect=min(timeout_seconds, 5),
        sock_read=timeout_seconds,
    )
    try:
        async with aiohttp.ClientSession(
            connector=connector,
            timeout=timeout,
            trust_env=False,
            headers={"User-Agent": USER_AGENT, "Accept": "*/*"},
        ) as session:
            for hop in range(MAX_REDIRECTS + 1):
                # validate_target_url resolves before the request; PublicOnlyResolver
                # independently checks every address again at the actual connection.
                if hop:
                    dns_started = time.perf_counter()
                    try:
                        target = await asyncio.to_thread(validate_target_url, current_url)
                    except UnsafeTarget:
                        return _failure(
                            checked_at,
                            started,
                            "redirect_blocked",
                            "A redirect pointed to an invalid or non-public destination.",
                            resolver=resolver,
                            status_code=status_code,
                            redirects=redirects,
                            final_url=final_url,
                            ttfb_ms=ttfb_ms,
                        )
                    dns_validation_ms += round((time.perf_counter() - dns_started) * 1000)

                request_started = time.perf_counter()
                try:
                    response = await session.get(target.url, allow_redirects=False)
                except aiohttp.ClientConnectorCertificateError:
                    return _failure(
                        checked_at,
                        started,
                        "tls_error",
                        "TLS certificate verification failed.",
                        resolver=resolver,
                        redirects=redirects,
                        final_url=final_url,
                    )
                except TimeoutError:
                    return _failure(
                        checked_at,
                        started,
                        "timeout",
                        "The request timed out.",
                        resolver=resolver,
                        redirects=redirects,
                        final_url=final_url,
                    )
                except aiohttp.ClientConnectorError as exc:
                    if isinstance(exc.os_error, BlockedDestinationError):
                        kind, message = (
                            "policy_error",
                            "The destination resolved to a non-public IP.",
                        )
                    elif isinstance(exc.os_error, socket.gaierror):
                        kind, message = "dns_error", "The target hostname could not be resolved."
                    else:
                        kind, message = (
                            "connection_error",
                            "The connection could not be established.",
                        )
                    return _failure(
                        checked_at,
                        started,
                        kind,
                        message,
                        resolver=resolver,
                        redirects=redirects,
                        final_url=final_url,
                    )
                except aiohttp.InvalidURL:
                    return _failure(
                        checked_at,
                        started,
                        "invalid_response",
                        "The target returned an invalid redirect URL.",
                        resolver=resolver,
                        redirects=redirects,
                        final_url=final_url,
                    )
                except aiohttp.ClientError:
                    return _failure(
                        checked_at,
                        started,
                        "request_error",
                        "The HTTP request failed.",
                        resolver=resolver,
                        redirects=redirects,
                        final_url=final_url,
                    )

                status_code = response.status
                final_url = str(response.url)
                ttfb_ms = round((time.perf_counter() - request_started) * 1000)
                if response.status in {301, 302, 303, 307, 308}:
                    location = response.headers.get("Location")
                    response.release()
                    if not location:
                        return _failure(
                            checked_at,
                            started,
                            "redirect_error",
                            "The server returned a redirect without a destination.",
                            resolver=resolver,
                            status_code=status_code,
                            redirects=redirects,
                            final_url=final_url,
                            ttfb_ms=ttfb_ms,
                        )
                    if hop >= MAX_REDIRECTS:
                        return _failure(
                            checked_at,
                            started,
                            "redirect_limit",
                            "The server exceeded the redirect limit.",
                            resolver=resolver,
                            status_code=status_code,
                            redirects=redirects,
                            final_url=final_url,
                            ttfb_ms=ttfb_ms,
                        )
                    current_url = urljoin(str(response.url), location)
                    redirects += 1
                    continue

                body = bytearray()
                try:
                    async for chunk in response.content.iter_chunked(64 * 1024):
                        body.extend(chunk)
                        if len(body) > MAX_RESPONSE_BYTES:
                            raise ResponseTooLargeError
                except ResponseTooLargeError:
                    response.close()
                    return _failure(
                        checked_at,
                        started,
                        "response_too_large",
                        "The response exceeded the 1 MiB limit.",
                        resolver=resolver,
                        status_code=status_code,
                        redirects=redirects,
                        final_url=final_url,
                        ttfb_ms=ttfb_ms,
                    )
                finally:
                    response.release()

                content_matches = expected_content is None or expected_content in body.decode(
                    "utf-8", errors="ignore"
                )
                is_up = status_code in expected_status_codes and content_matches
                if is_up:
                    error_type = error_message = None
                elif status_code not in expected_status_codes:
                    error_type = "unexpected_status"
                    error_message = f"Unexpected HTTP status {status_code}."
                else:
                    error_type = "content_mismatch"
                    error_message = "The expected response content was not found."
                return UptimeResult(
                    checked_at=checked_at,
                    is_up=is_up,
                    status_code=status_code,
                    response_time_ms=round((time.perf_counter() - started) * 1000),
                    dns_time_ms=dns_validation_ms + resolver.elapsed_ms,
                    ttfb_ms=ttfb_ms,
                    redirect_count=redirects,
                    final_url=final_url,
                    error_type=error_type,
                    error_message=error_message,
                )
    except TimeoutError:
        return _failure(
            checked_at,
            started,
            "timeout",
            "The request timed out.",
            resolver=resolver,
            status_code=status_code,
            redirects=redirects,
            final_url=final_url,
            ttfb_ms=ttfb_ms,
        )
    return _failure(
        checked_at,
        started,
        "request_error",
        "The HTTP request did not complete.",
        resolver=resolver,
        status_code=status_code,
        redirects=redirects,
        final_url=final_url,
        ttfb_ms=ttfb_ms,
    )
