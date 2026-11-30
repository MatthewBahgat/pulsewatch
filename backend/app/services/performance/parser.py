from __future__ import annotations

from typing import Any


def _score(report: dict[str, Any], key: str) -> int | None:
    value = report.get("categories", {}).get(key, {}).get("score")
    return round(value * 100) if isinstance(value, (int, float)) else None


def parse_lighthouse_report(report: dict[str, Any]) -> dict[str, Any]:
    """Extract comparable Lighthouse lab metrics without inventing absent values."""
    audits = report.get("audits", {})

    def numeric(key: str) -> float | None:
        value = audits.get(key, {}).get("numericValue")
        return float(value) if isinstance(value, (int, float)) else None

    requests = audits.get("network-requests", {}).get("details", {}).get("items", [])
    return {
        "performance_score": _score(report, "performance"),
        "accessibility_score": _score(report, "accessibility"),
        "best_practices_score": _score(report, "best-practices"),
        "seo_score": _score(report, "seo"),
        "fcp_ms": numeric("first-contentful-paint"),
        "lcp_ms": numeric("largest-contentful-paint"),
        "cls": numeric("cumulative-layout-shift"),
        "tbt_ms": numeric("total-blocking-time"),
        "speed_index_ms": numeric("speed-index"),
        "total_byte_weight": int(numeric("total-byte-weight") or 0) or None,
        "request_count": len(requests) if isinstance(requests, list) else None,
        "lighthouse_version": report.get("lighthouseVersion"),
        "chrome_version": report.get("environment", {}).get("hostUserAgent"),
    }
