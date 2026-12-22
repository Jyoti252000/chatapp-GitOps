"""Namespace health check: one command that answers "what's broken right now?".

    python -m sre.health --namespace chat-app          # human-readable report
    python -m sre.health --namespace chat-app --json   # for scripts / the MCP server

Exit code: 0 healthy, 1 warnings only, 2 at least one critical finding,
so it can gate a deploy step or run from cron.
"""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone

from . import kube

CRITICAL = "critical"
WARNING = "warning"
INFO = "info"
_SEVERITY_ORDER = {CRITICAL: 0, WARNING: 1, INFO: 2}

# Waiting reasons that mean the container will not come up without intervention.
BAD_WAITING_REASONS = {
    "CrashLoopBackOff",
    "ImagePullBackOff",
    "ErrImagePull",
    "CreateContainerConfigError",
    "CreateContainerError",
    "InvalidImageName",
}
RESTART_WARN_THRESHOLD = 5

# Maps a finding to the runbook that covers it.
RUNBOOKS = {
    "CrashLoopBackOff": "runbooks/ChatappPodCrashLooping.md",
    "OOMKilled": "runbooks/ChatappContainerOOMKilled.md",
    "ImagePullBackOff": "runbooks/ChatappDeploymentReplicasUnavailable.md",
    "ErrImagePull": "runbooks/ChatappDeploymentReplicasUnavailable.md",
    "DeploymentUnavailable": "runbooks/ChatappDeploymentReplicasUnavailable.md",
    "MongoDBNotReady": "runbooks/ChatappMongoDBNotReady.md",
    "PVCNotBound": "runbooks/ChatappPVCPending.md",
}


@dataclass
class Finding:
    severity: str
    kind: str          # Pod / Deployment / StatefulSet / PVC / Events
    name: str
    reason: str
    message: str
    runbook: str | None = None


def _finding(severity, kind, name, reason, message):
    return Finding(severity, kind, name, reason, message, RUNBOOKS.get(reason))


def check_pods(pods: list[dict]) -> list[Finding]:
    out: list[Finding] = []
    for pod in pods:
        name = pod["metadata"]["name"]
        status = pod.get("status", {})
        phase = status.get("phase", "Unknown")

        if phase == "Succeeded":
            continue
        if phase == "Failed":
            out.append(_finding(CRITICAL, "Pod", name, "Failed",
                                status.get("message") or "pod phase is Failed"))
            continue
        if phase == "Pending":
            why = next((c.get("message", "") for c in status.get("conditions", [])
                        if c.get("type") == "PodScheduled" and c.get("status") == "False"), "")
            if why:
                out.append(_finding(WARNING, "Pod", name, "Unschedulable", why))
            # A Pending pod may also have containers stuck waiting; fall through.

        all_ready = True
        for cs in status.get("containerStatuses", []):
            cname = cs.get("name", "?")
            ready = cs.get("ready", False)
            all_ready &= ready
            waiting = (cs.get("state") or {}).get("waiting") or {}
            reason = waiting.get("reason")
            if reason in BAD_WAITING_REASONS:
                out.append(_finding(CRITICAL, "Pod", name, reason,
                                    f"container {cname}: {waiting.get('message') or reason}"))
            last = (cs.get("lastState") or {}).get("terminated") or {}
            if last.get("reason") == "OOMKilled":
                out.append(_finding(WARNING, "Pod", name, "OOMKilled",
                                    f"container {cname} was last killed for running out of memory"))
            restarts = cs.get("restartCount", 0)
            if restarts >= RESTART_WARN_THRESHOLD and reason not in BAD_WAITING_REASONS:
                out.append(_finding(WARNING, "Pod", name, "HighRestarts",
                                    f"container {cname} has restarted {restarts} times"))

        if phase == "Running" and status.get("containerStatuses") and not all_ready:
            if not any(f.name == name and f.severity == CRITICAL for f in out):
                out.append(_finding(WARNING, "Pod", name, "NotReady",
                                    "running but failing its readiness probe"))
    return out


def _replica_check(kind: str, name: str, desired: int, ready: int, reason: str) -> Finding | None:
    if ready >= desired:
        return None
    severity = CRITICAL if ready == 0 and desired > 0 else WARNING
    return _finding(severity, kind, name, reason, f"{ready}/{desired} replicas ready")


def check_workloads(deployments: list[dict], statefulsets: list[dict]) -> list[Finding]:
    out = []
    for d in deployments:
        f = _replica_check("Deployment", d["metadata"]["name"],
                           d.get("spec", {}).get("replicas", 1),
                           d.get("status", {}).get("availableReplicas", 0),
                           "DeploymentUnavailable")
        if f:
            out.append(f)
    for s in statefulsets:
        name = s["metadata"]["name"]
        f = _replica_check("StatefulSet", name,
                           s.get("spec", {}).get("replicas", 1),
                           s.get("status", {}).get("readyReplicas", 0),
                           "MongoDBNotReady" if name == "mongodb" else "StatefulSetNotReady")
        if f:
            out.append(f)
    return out


def check_pvcs(pvcs: list[dict]) -> list[Finding]:
    return [
        _finding(WARNING, "PVC", p["metadata"]["name"], "PVCNotBound",
                 f"phase is {p.get('status', {}).get('phase', 'Unknown')}")
        for p in pvcs
        if p.get("status", {}).get("phase") != "Bound"
    ]


def _event_time(ev: dict) -> datetime | None:
    raw = ev.get("lastTimestamp") or ev.get("eventTime") or ev.get("metadata", {}).get("creationTimestamp")
    if not raw:
        return None
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None


def summarize_events(events: list[dict], window_minutes: int = 30,
                     now: datetime | None = None) -> list[Finding]:
    """Recent Warning events, grouped by (object, reason) so the report stays short."""
    now = now or datetime.now(timezone.utc)
    since = now - timedelta(minutes=window_minutes)
    groups: dict[tuple[str, str], dict] = {}
    for ev in events:
        if ev.get("type") != "Warning":
            continue
        t = _event_time(ev)
        if t is not None and t < since:
            continue
        obj = ev.get("involvedObject", {})
        key = (f"{obj.get('kind', '?')}/{obj.get('name', '?')}", ev.get("reason", "?"))
        message = " ".join((ev.get("message") or "").split())  # Kyverno etc. send multi-line text
        g = groups.setdefault(key, {"count": 0, "message": message})
        g["count"] += ev.get("count", 1) or 1
    return [
        Finding(INFO, "Events", obj, reason, f"x{g['count']}: {g['message'][:200]}")
        for (obj, reason), g in sorted(groups.items(), key=lambda kv: -kv[1]["count"])
    ]


def analyze(pods, deployments, statefulsets, pvcs, events, now=None) -> list[Finding]:
    findings = (check_pods(pods) + check_workloads(deployments, statefulsets)
                + check_pvcs(pvcs) + summarize_events(events, now=now))
    return sorted(findings, key=lambda f: _SEVERITY_ORDER[f.severity])


def collect(namespace: str) -> list[Finding]:
    return analyze(
        kube.get_json("pods", namespace),
        kube.get_json("deployments", namespace),
        kube.get_json("statefulsets", namespace),
        kube.get_json("persistentvolumeclaims", namespace),
        kube.get_json("events", namespace),
    )


def exit_code(findings: list[Finding]) -> int:
    if any(f.severity == CRITICAL for f in findings):
        return 2
    if any(f.severity == WARNING for f in findings):
        return 1
    return 0


def render(findings: list[Finding], namespace: str) -> str:
    problems = [f for f in findings if f.severity != INFO]
    lines = [f"Health of namespace '{namespace}': "
             + ("HEALTHY" if not problems else f"{len(problems)} problem(s)")]
    for f in findings:
        lines.append(f"  [{f.severity.upper():8}] {f.kind}/{f.name}: {f.reason} - {f.message}")
        if f.runbook:
            lines.append(f"             runbook: {f.runbook}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("-n", "--namespace", default="chat-app")
    parser.add_argument("--json", action="store_true", help="print findings as JSON")
    args = parser.parse_args(argv)
    try:
        findings = collect(args.namespace)
    except (kube.KubectlError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 3
    if args.json:
        print(json.dumps([asdict(f) for f in findings], indent=2))
    else:
        print(render(findings, args.namespace))
    return exit_code(findings)


if __name__ == "__main__":
    sys.exit(main())
