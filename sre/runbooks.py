"""Look up the runbook for an alert, using the alert rules as the index.

The rules file's runbook_url annotations are the source of truth, so an alert and its
runbook can't drift apart without tests/test_runbooks.py failing.
"""
from __future__ import annotations

import re
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
RULES_FILE = REPO_ROOT / "helm" / "chatapp" / "files" / "prometheus-rules.yaml"
RUNBOOK_DIR = REPO_ROOT / "runbooks"
_ALERT_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,99}$")


def load_rules(path: Path = RULES_FILE) -> list[dict]:
    doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    return [rule for group in doc["groups"] for rule in group["rules"] if "alert" in rule]


def runbook_index(path: Path = RULES_FILE) -> dict[str, Path]:
    """alert name -> local runbook file, derived from each rule's runbook_url."""
    index = {}
    for rule in load_rules(path):
        url = rule.get("annotations", {}).get("runbook_url", "")
        index[rule["alert"]] = RUNBOOK_DIR / url.rsplit("/", 1)[-1]
    return index


def get_runbook(alert_name: str) -> str:
    if not _ALERT_RE.match(alert_name or ""):
        raise ValueError(f"invalid alert name: {alert_name!r}")
    index = runbook_index()
    if alert_name not in index:
        raise KeyError(f"no alert named {alert_name!r}; known alerts: {', '.join(sorted(index))}")
    return index[alert_name].read_text(encoding="utf-8")


def list_alerts() -> list[dict]:
    return [
        {
            "alert": r["alert"],
            "severity": r.get("labels", {}).get("severity"),
            "for": r.get("for", "0s"),
            "summary": r.get("annotations", {}).get("summary"),
            "expr": " ".join(r["expr"].split()),
        }
        for r in load_rules()
    ]
