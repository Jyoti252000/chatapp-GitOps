from datetime import datetime, timezone

import pytest

from sre import health, kube
from sre.health import CRITICAL, INFO, WARNING

NOW = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)


def pod(name, phase="Running", containers=None, conditions=None):
    return {"metadata": {"name": name},
            "status": {"phase": phase, "containerStatuses": containers or [],
                       "conditions": conditions or []}}


def container(name="app", ready=True, waiting=None, last_terminated=None, restarts=0):
    cs = {"name": name, "ready": ready, "restartCount": restarts, "state": {}, "lastState": {}}
    if waiting:
        cs["state"]["waiting"] = {"reason": waiting, "message": f"{waiting} msg"}
    else:
        cs["state"]["running"] = {}
    if last_terminated:
        cs["lastState"]["terminated"] = {"reason": last_terminated}
    return cs


def reasons(findings):
    return {(f.name, f.reason, f.severity) for f in findings}


def test_healthy_namespace_has_no_findings():
    findings = health.analyze(
        pods=[pod("backend-1", containers=[container()])],
        deployments=[{"metadata": {"name": "backend"}, "spec": {"replicas": 1},
                      "status": {"availableReplicas": 1}}],
        statefulsets=[{"metadata": {"name": "mongodb"}, "spec": {"replicas": 1},
                       "status": {"readyReplicas": 1}}],
        pvcs=[{"metadata": {"name": "data"}, "status": {"phase": "Bound"}}],
        events=[], now=NOW)
    assert findings == []
    assert health.exit_code(findings) == 0


def test_crashloop_is_critical_and_links_runbook():
    findings = health.check_pods([pod("backend-1", containers=[
        container(ready=False, waiting="CrashLoopBackOff", restarts=12)])])
    assert reasons(findings) == {("backend-1", "CrashLoopBackOff", CRITICAL)}
    assert findings[0].runbook == "runbooks/ChatappPodCrashLooping.md"
    # High restarts aren't reported twice for a pod that's already crash-looping.
    assert not any(f.reason == "HighRestarts" for f in findings)


def test_image_pull_failure_is_critical():
    findings = health.check_pods([pod("frontend-1", phase="Pending", containers=[
        container(ready=False, waiting="ImagePullBackOff")])])
    assert ("frontend-1", "ImagePullBackOff", CRITICAL) in reasons(findings)


def test_oomkilled_and_high_restarts_are_warnings():
    findings = health.check_pods([pod("backend-1", containers=[
        container(last_terminated="OOMKilled", restarts=7)])])
    assert reasons(findings) == {("backend-1", "OOMKilled", WARNING),
                                 ("backend-1", "HighRestarts", WARNING)}


def test_running_but_not_ready():
    findings = health.check_pods([pod("backend-1", containers=[container(ready=False)])])
    assert reasons(findings) == {("backend-1", "NotReady", WARNING)}


def test_unschedulable_pending_pod():
    findings = health.check_pods([pod("mongodb-0", phase="Pending", conditions=[
        {"type": "PodScheduled", "status": "False",
         "message": "0/2 nodes are available: pod has unbound immediate PersistentVolumeClaims"}])])
    assert reasons(findings) == {("mongodb-0", "Unschedulable", WARNING)}
    assert "unbound" in findings[0].message


def test_completed_pods_are_ignored():
    assert health.check_pods([pod("job-1", phase="Succeeded")]) == []


def test_workload_with_zero_ready_is_critical_partial_is_warning():
    findings = health.check_workloads(
        deployments=[
            {"metadata": {"name": "backend"}, "spec": {"replicas": 2}, "status": {"availableReplicas": 1}},
            {"metadata": {"name": "frontend"}, "spec": {"replicas": 1}, "status": {}},
        ],
        statefulsets=[{"metadata": {"name": "mongodb"}, "spec": {"replicas": 1}, "status": {}}])
    assert reasons(findings) == {
        ("backend", "DeploymentUnavailable", WARNING),
        ("frontend", "DeploymentUnavailable", CRITICAL),
        ("mongodb", "MongoDBNotReady", CRITICAL),
    }
    mongo = next(f for f in findings if f.name == "mongodb")
    assert mongo.runbook == "runbooks/ChatappMongoDBNotReady.md"


def test_unbound_pvc():
    findings = health.check_pvcs([
        {"metadata": {"name": "mongodb-storage-mongodb-0"}, "status": {"phase": "Pending"}},
        {"metadata": {"name": "ok"}, "status": {"phase": "Bound"}}])
    assert reasons(findings) == {("mongodb-storage-mongodb-0", "PVCNotBound", WARNING)}


def test_events_are_grouped_and_old_ones_dropped():
    ev = lambda reason, ts, count=1, type_="Warning": {
        "type": type_, "reason": reason, "message": f"{reason} happened", "count": count,
        "lastTimestamp": ts, "involvedObject": {"kind": "Pod", "name": "backend-1"}}
    findings = health.summarize_events([
        ev("BackOff", "2026-12-22T11:55:00Z", count=4),
        ev("BackOff", "2026-12-22T11:58:00Z", count=2),
        ev("Unhealthy", "2026-12-22T09:00:00Z"),               # older than 30 min
        ev("Scheduled", "2026-12-22T11:59:00Z", type_="Normal"),  # not a warning
    ], now=NOW)
    assert len(findings) == 1
    assert findings[0].severity == INFO
    assert findings[0].reason == "BackOff"
    assert findings[0].message.startswith("x6:")


def test_exit_codes_and_sorting():
    findings = health.analyze(
        pods=[pod("a", containers=[container(ready=False)]),
              pod("b", containers=[container(ready=False, waiting="CrashLoopBackOff")])],
        deployments=[], statefulsets=[], pvcs=[], events=[], now=NOW)
    assert findings[0].severity == CRITICAL       # critical sorted first
    assert health.exit_code(findings) == 2
    assert health.exit_code([f for f in findings if f.severity == WARNING]) == 1


def test_render_mentions_runbook():
    text = health.render(health.check_pods([pod("b", containers=[
        container(ready=False, waiting="CrashLoopBackOff")])]), "chat-app")
    assert "1 problem(s)" in text
    assert "runbooks/ChatappPodCrashLooping.md" in text


@pytest.mark.parametrize("bad", ["", "Backend", "a;rm -rf /", "--all-namespaces", "-n", "x" * 300])
def test_kube_rejects_unsafe_names(bad):
    with pytest.raises(ValueError):
        kube.validate_name(bad)


def test_main_reports_kubectl_errors(monkeypatch, capsys):
    def boom(*_a, **_k):
        raise kube.KubectlError("no cluster")
    monkeypatch.setattr(kube, "get_json", boom)
    assert health.main(["-n", "chat-app"]) == 3
    assert "no cluster" in capsys.readouterr().err
