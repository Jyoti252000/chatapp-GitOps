"""Tests the MCP server through a real MCP client (in-process), with kubectl and
Prometheus stubbed so no cluster is needed."""
import json

import anyio
import pytest

pytest.importorskip("mcp")
from mcp import Client  # noqa: E402

from sre import health, kube, mcp_server, prometheus  # noqa: E402

EXPECTED_TOOLS = {
    "check_namespace_health", "get_pod_logs", "describe_pod", "query_prometheus",
    "list_firing_alerts", "list_alert_rules", "get_runbook",
}


def call(name, args=None):
    async def go():
        async with Client(mcp_server.server) as client:
            return await client.call_tool(name, args or {})
    return anyio.run(go)


def text_of(result):
    return "".join(getattr(c, "text", "") for c in result.content)


def test_exposes_only_read_only_tools():
    async def go():
        async with Client(mcp_server.server) as client:
            return (await client.list_tools()).tools
    tools = anyio.run(go)
    assert {t.name for t in tools} == EXPECTED_TOOLS
    for t in tools:
        assert t.annotations.read_only_hint is True, t.name
        assert t.annotations.destructive_hint is False, t.name


def test_triage_prompt():
    async def go():
        async with Client(mcp_server.server) as client:
            return await client.get_prompt("triage_incident", {"namespace": "chat-app"})
    result = anyio.run(go)
    assert "get_runbook" in result.messages[0].content.text


def test_check_namespace_health(monkeypatch):
    finding = health.Finding("critical", "Pod", "backend-1", "CrashLoopBackOff", "boom",
                             "runbooks/ChatappPodCrashLooping.md")
    monkeypatch.setattr(health, "collect", lambda ns: [finding] if ns == "chat-app" else [])
    result = call("check_namespace_health", {"namespace": "chat-app"})
    assert not result.is_error
    assert "CrashLoopBackOff" in text_of(result)


def test_rejects_unsafe_namespace(monkeypatch):
    monkeypatch.setattr(health, "collect", lambda ns: pytest.fail("must not reach kubectl"))
    result = call("check_namespace_health", {"namespace": "chat-app; rm -rf /"})
    assert result.is_error


def test_get_pod_logs_passes_previous_flag(monkeypatch):
    seen = {}

    def fake_run(args, timeout=30):
        seen["args"] = args
        return "MongooseServerSelectionError\n"
    monkeypatch.setattr(kube, "run", fake_run)
    result = call("get_pod_logs", {"pod": "backend-1", "previous": True, "tail": 5000})
    assert "MongooseServerSelectionError" in text_of(result)
    assert seen["args"] == ["logs", "backend-1", "-n", "chat-app", "--tail=1000", "--previous"]


def test_get_pod_logs_rejects_flag_injection(monkeypatch):
    monkeypatch.setattr(kube, "run", lambda *a, **k: pytest.fail("must not reach kubectl"))
    assert call("get_pod_logs", {"pod": "--all-namespaces"}).is_error


def test_get_runbook_tool():
    result = call("get_runbook", {"alert_name": "ChatappMongoDBNotReady"})
    assert "Never delete the PVC" in text_of(result)


def test_list_alert_rules_tool():
    assert "ChatappPVCAlmostFull" in text_of(call("list_alert_rules"))


def test_prometheus_tools(monkeypatch):
    def fake_get(path, params=None):
        if path == "/api/v1/query":
            return {"resultType": "vector",
                    "result": [{"metric": {"pod": "backend-1"}, "value": [0, "0.93"]}]}
        return {"alerts": [{"labels": {"alertname": "ChatappPodCrashLooping", "severity": "critical"},
                            "annotations": {"summary": "s", "runbook_url": "u"},
                            "state": "firing", "activeAt": "2026-12-22T10:00:00Z"}]}
    monkeypatch.setattr(prometheus, "_get", fake_get)
    assert "0.93" in text_of(call("query_prometheus", {"promql": "up"}))
    alerts = text_of(call("list_firing_alerts"))
    assert "ChatappPodCrashLooping" in alerts and "firing" in alerts


def test_prometheus_unreachable_is_reported_as_tool_error(monkeypatch):
    monkeypatch.setenv("PROMETHEUS_URL", "http://127.0.0.1:9")  # nothing listens here
    result = call("list_firing_alerts")
    assert result.is_error
    assert "cannot reach Prometheus" in text_of(result)


def test_truncate_keeps_the_end_of_long_output():
    out = mcp_server._truncate("x" * 30_000 + "LAST LINE")
    assert out.endswith("characters]") and "LAST LINE" in out
    assert json.dumps(out)  # still plain text
