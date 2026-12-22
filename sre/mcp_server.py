"""MCP server for AI-assisted incident triage on the chatapp platform.

Lets an MCP client (Claude Desktop, Claude Code, any MCP-capable agent) investigate an
incident the way an on-call engineer would: check namespace health, read the firing
alerts, pull logs and pod details, run PromQL, and open the matching runbook.

Every tool is READ-ONLY by design. The agent can diagnose and recommend; a human
makes changes, through Git, so ArgoCD stays the only thing that writes to the cluster.

Run (stdio):   python -m sre.mcp_server
Config:        KUBECONFIG / current kubectl context, PROMETHEUS_URL (default http://localhost:9090)
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import asdict

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from . import health, kube, prometheus, runbooks

MAX_OUTPUT_CHARS = 20_000
READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False,
                            idempotent_hint=True, open_world_hint=False)

server = MCPServer(
    name="chatapp-sre",
    title="Chatapp SRE triage",
    instructions=(
        "Read-only tools for triaging incidents on the chatapp Kubernetes platform "
        "(namespace chat-app). Start with check_namespace_health and list_firing_alerts, "
        "then drill down with get_pod_logs / describe_pod / query_prometheus, and always "
        "open the alert's runbook with get_runbook before recommending a fix. Never suggest "
        "kubectl edits as the final fix: ArgoCD self-heals, so permanent fixes go through Git."
    ),
)


@contextmanager
def _anticipated():
    """Turn failures we expect (bad input, kubectl or Prometheus unavailable) into
    ToolErrors, so the model sees the actual reason instead of a generic crash."""
    try:
        yield
    except (kube.KubectlError, prometheus.PrometheusError, ValueError, KeyError) as exc:
        message = exc.args[0] if isinstance(exc, KeyError) and exc.args else str(exc)
        raise ToolError(message) from exc


def _truncate(text: str) -> str:
    if len(text) <= MAX_OUTPUT_CHARS:
        return text
    return text[-MAX_OUTPUT_CHARS:] + f"\n[truncated to last {MAX_OUTPUT_CHARS} characters]"


@server.tool(annotations=READ_ONLY)
def check_namespace_health(namespace: str = "chat-app") -> list[dict]:
    """Find what's broken in a namespace right now: crash loops, image pull errors,
    OOM kills, unready workloads, unbound volumes and recent warning events.
    Each finding has a severity and, where one exists, the runbook to follow."""
    with _anticipated():
        kube.validate_name(namespace, "namespace")
        return [asdict(f) for f in health.collect(namespace)]


@server.tool(annotations=READ_ONLY)
def get_pod_logs(pod: str, namespace: str = "chat-app", container: str | None = None,
                 previous: bool = False, tail: int = 100) -> str:
    """Recent logs for a pod. Set previous=true to read the logs of the container
    instance that crashed (essential for CrashLoopBackOff). tail is capped at 1000 lines."""
    with _anticipated():
        return _truncate(kube.logs(pod, namespace, container=container, previous=previous, tail=tail))


@server.tool(annotations=READ_ONLY)
def describe_pod(pod: str, namespace: str = "chat-app") -> str:
    """`kubectl describe pod`: container states, exit codes, probe config and events."""
    with _anticipated():
        return _truncate(kube.describe_pod(pod, namespace))


@server.tool(annotations=READ_ONLY)
def query_prometheus(promql: str) -> list[dict]:
    """Run an instant PromQL query, e.g.
    container_memory_working_set_bytes{namespace="chat-app", container!=""}"""
    with _anticipated():
        return prometheus.query(promql)[:200]


@server.tool(annotations=READ_ONLY)
def list_firing_alerts() -> list[dict]:
    """Alerts currently pending or firing in Prometheus, with severity and runbook link."""
    with _anticipated():
        return prometheus.firing_alerts()


@server.tool(annotations=READ_ONLY)
def list_alert_rules() -> list[dict]:
    """Every alert this platform defines: name, severity, 'for' duration and PromQL."""
    with _anticipated():
        return runbooks.list_alerts()


@server.tool(annotations=READ_ONLY)
def get_runbook(alert_name: str) -> str:
    """The runbook (markdown) for an alert, e.g. ChatappPodCrashLooping."""
    with _anticipated():
        return runbooks.get_runbook(alert_name)


@server.prompt()
def triage_incident(namespace: str = "chat-app") -> str:
    """Step-by-step incident triage using these tools."""
    return (
        f"You are on call for the chatapp platform. Triage namespace '{namespace}':\n"
        "1. Call check_namespace_health and list_firing_alerts. State the user impact first.\n"
        "2. For each critical finding, open its runbook with get_runbook and follow its triage steps "
        "using get_pod_logs (previous=true for crash loops), describe_pod and query_prometheus.\n"
        "3. Report: impact, most likely root cause with the evidence, the immediate mitigation, "
        "and the permanent fix as a Git change. Say what you could not verify.\n"
        "Do not guess: if the data doesn't show the cause, say what to check next."
    )


def main() -> None:
    server.run("stdio")


if __name__ == "__main__":
    main()
