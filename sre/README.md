# SRE tooling

Small, tested Python tools for operating the chatapp platform. They read from the cluster and
Prometheus and never change anything: fixes go through Git and ArgoCD.

```bash
python -m venv .venv
.venv/Scripts/activate            # Windows (macOS/Linux: source .venv/bin/activate)
pip install -r requirements.txt -r requirements-dev.txt
python -m pytest                  # 39 tests, no cluster needed
```

## `sre.health`: what's broken right now?

```bash
python -m sre.health --namespace chat-app
python -m sre.health --namespace chat-app --json
```

Checks pods (CrashLoopBackOff, image pull errors, OOMKilled, high restarts, not ready,
unschedulable), Deployments and StatefulSets (ready vs desired replicas), PVCs (not bound), and
groups recent Warning events. Each finding links to its runbook.

Exit codes: `0` healthy, `1` warnings, `2` critical, `3` couldn't reach the cluster. That makes it
usable as a post-deploy gate or a cron check.

Example output against a namespace with a crashing pod:
```
Health of namespace 'sre-demo': 2 problem(s)
  [CRITICAL] Pod/crasher-6944d95996-rsztf: CrashLoopBackOff - container app: back-off 40s restarting failed container=app ...
             runbook: runbooks/ChatappPodCrashLooping.md
  [CRITICAL] Deployment/crasher: DeploymentUnavailable - 0/1 replicas ready
             runbook: runbooks/ChatappDeploymentReplicasUnavailable.md
```

## `sre.mcp_server`: AI-assisted incident triage over MCP

A [Model Context Protocol](https://modelcontextprotocol.io) server that gives an AI assistant
(Claude Desktop, Claude Code, or any MCP client) the same read-only view an on-call engineer has.

| Tool | What it does |
|---|---|
| `check_namespace_health` | Runs `sre.health` and returns structured findings |
| `list_firing_alerts` | Pending and firing alerts from Prometheus, with runbook links |
| `get_pod_logs` | Pod logs, including `previous=true` for the crashed container |
| `describe_pod` | Container states, exit codes, probes, events |
| `query_prometheus` | Instant PromQL query |
| `list_alert_rules` | Every alert this platform defines |
| `get_runbook` | The runbook for an alert |

There's also a `triage_incident` prompt that walks the model through impact → evidence →
runbook → mitigation → permanent fix.

**Safety by design**
- Every tool is annotated read-only. No exec, delete, scale or apply.
- kubectl is run without a shell, and names are validated against Kubernetes naming rules, so a
  model can't inject flags (`--all-namespaces`) or commands.
- Output is capped, and expected failures (no cluster, Prometheus down, unknown alert) come back as
  readable tool errors the model can act on.

**Use it from Claude Desktop / Claude Code.** Add to your MCP config:
```json
{
  "mcpServers": {
    "chatapp-sre": {
      "command": "C:/path/to/chatapp-gitops/.venv/Scripts/python.exe",
      "args": ["-m", "sre.mcp_server"],
      "env": {
        "PYTHONPATH": "C:/path/to/chatapp-gitops",
        "PROMETHEUS_URL": "http://localhost:9090"
      }
    }
  }
}
```
Then port-forward Prometheus (`kubectl -n monitoring port-forward svc/kube-prometheus-stack-prometheus 9090`)
and ask: *"Triage the chat-app namespace."*
