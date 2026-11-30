import json
import os
import re
from pathlib import Path

ROOT = Path(os.getenv("REPORTS_DIR", "/var/lib/pulsewatch/reports"))


def save_report(test_id: str, report: dict) -> str:
    if not re.fullmatch(r"[0-9a-f-]{36}", test_id):
        raise ValueError("invalid report id")
    ROOT.mkdir(parents=True, exist_ok=True)
    key = f"{test_id}.json"
    target = ROOT / key
    temp = ROOT / f".{key}.tmp"
    temp.write_text(json.dumps(report, separators=(",", ":")), encoding="utf-8")
    temp.replace(target)
    return key


def read_report(key: str) -> dict:
    if not re.fullmatch(r"[0-9a-f-]{36}\.json", key):
        raise ValueError("invalid report key")
    return json.loads((ROOT / key).read_text(encoding="utf-8"))
