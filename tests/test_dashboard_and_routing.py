"""Static checks for the Grafana dashboard and the Alertmanager routing.

PromQL syntax of every dashboard query is checked separately by promtool in CI
(see monitoring/tests/dashboard_queries.py)."""
import json
import re
from pathlib import Path

import yaml

from sre import runbooks

CHART = Path(__file__).resolve().parent.parent / "helm" / "chatapp"
DASHBOARD = json.loads((CHART / "files" / "grafana-dashboard.json").read_text(encoding="utf-8"))
ROUTING = yaml.safe_load((CHART / "files" / "alertmanager-routing.yaml").read_text(encoding="utf-8"))
ALERTS = {r["alert"]: r for r in runbooks.load_rules()}


def _panels():
    return [p for p in DASHBOARD["panels"] if p["type"] != "row"]


def _exprs():
    return [t["expr"] for p in _panels() for t in p["targets"]]


# --- dashboard ----------------------------------------------------------------

def test_dashboard_identity():
    assert DASHBOARD["uid"] == "chatapp-overview"
    assert DASHBOARD["title"] == "Chatapp / Service overview"


def test_panel_ids_unique_and_layout_fits_grid():
    ids = [p["id"] for p in DASHBOARD["panels"]]
    assert len(ids) == len(set(ids))
    for p in DASHBOARD["panels"]:
        g = p["gridPos"]
        assert g["x"] + g["w"] <= 24, p["title"]


def test_every_query_is_scoped_to_chat_app():
    for expr in _exprs():
        for selector in re.findall(r"\b[a-zA-Z_:]+\{[^}]*\}", expr):
            assert 'namespace="chat-app"' in selector, f"unscoped selector: {selector}"


def test_every_panel_uses_the_datasource_variable():
    for p in _panels():
        assert p["datasource"]["uid"] == "${datasource}", p["title"]
        for t in p["targets"]:
            assert t["datasource"]["uid"] == "${datasource}", p["title"]


def test_dashboard_covers_every_alert_signal():
    """Each alert's main metric shows up on the dashboard, so whoever is paged can see it."""
    joined = "\n".join(_exprs())
    for name, rule in ALERTS.items():
        metrics = re.findall(r"\b(kube_[a-z_]+|container_[a-z_]+|kubelet_[a-z_]+)\{", rule["expr"])
        assert any(m in joined for m in metrics), f"{name}: none of {metrics} are on the dashboard"


def test_every_panel_explains_itself():
    for p in _panels():
        assert p.get("description"), f"panel {p['title']!r} has no description"


# --- alert routing ------------------------------------------------------------

def test_routes_point_at_defined_receivers():
    receivers = {r["name"] for r in ROUTING["receivers"]}
    route = ROUTING["route"]
    assert route["receiver"] in receivers
    for child in route["routes"]:
        assert child["receiver"] in receivers


def test_critical_alerts_page_on_call_faster_than_warnings():
    route = ROUTING["route"]
    critical = next(r for r in route["routes"]
                    if {"name": "severity", "value": "critical"} in r["matchers"])
    assert critical["receiver"] == "chatapp-oncall"
    assert critical["groupWait"] == "10s"
    assert critical["repeatInterval"] == "1h" and route["repeatInterval"] == "4h"


def test_every_alert_severity_has_a_route():
    severities = {r["labels"]["severity"] for r in ALERTS.values()}
    assert severities <= {"critical", "warning"}   # warning falls through to the default route


def test_every_receiver_sends_resolved_and_links_the_runbook():
    for r in ROUTING["receivers"]:
        for cfg in r["slackConfigs"]:
            assert cfg["sendResolved"] is True
            assert ".Annotations.runbook_url" in cfg["text"]
            assert cfg["apiURL"] == {"name": "alertmanager-slack", "key": "url"}


def test_inhibit_rules_reference_real_alerts():
    for rule in ROUTING["inhibitRules"]:
        for m in rule["sourceMatch"] + rule["targetMatch"]:
            if m["name"] != "alertname":
                continue
            names = m["value"].split("|") if m.get("matchType") == "=~" else [m["value"]]
            for n in names:
                assert n in ALERTS, f"inhibit rule references unknown alert {n}"
