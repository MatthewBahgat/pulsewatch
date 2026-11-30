from app.services.performance.parser import parse_lighthouse_report


def test_parse_lighthouse_report_extracts_scores_and_lab_metrics():
    report = {
        "lighthouseVersion": "13.6.0",
        "environment": {"hostUserAgent": "Chrome/130"},
        "categories": {"performance": {"score": 0.876}, "seo": {"score": 0.95}},
        "audits": {
            "first-contentful-paint": {"numericValue": 1234.5},
            "largest-contentful-paint": {"numericValue": 2456},
            "cumulative-layout-shift": {"numericValue": 0.04},
            "total-blocking-time": {"numericValue": 200},
            "speed-index": {"numericValue": 1400},
            "total-byte-weight": {"numericValue": 654321},
            "network-requests": {"details": {"items": [{}, {}, {}]}},
        },
    }
    metrics = parse_lighthouse_report(report)
    assert metrics["performance_score"] == 88
    assert metrics["seo_score"] == 95
    assert metrics["accessibility_score"] is None
    assert metrics["fcp_ms"] == 1234.5
    assert metrics["lcp_ms"] == 2456
    assert metrics["cls"] == 0.04
    assert metrics["tbt_ms"] == 200
    assert metrics["total_byte_weight"] == 654321
    assert metrics["request_count"] == 3
    assert metrics["lighthouse_version"] == "13.6.0"
