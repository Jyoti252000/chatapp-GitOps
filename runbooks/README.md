# Runbooks

One runbook per alert in [`helm/chatapp/files/prometheus-rules.yaml`](../helm/chatapp/files/prometheus-rules.yaml).
Every alert links here via its `runbook_url` annotation, so the page an on-call engineer opens
from Alertmanager is the page that tells them what to do.

| Alert | Severity | Runbook |
|---|---|---|
| `ChatappPodCrashLooping` | critical | [ChatappPodCrashLooping.md](ChatappPodCrashLooping.md) |
| `ChatappMongoDBNotReady` | critical | [ChatappMongoDBNotReady.md](ChatappMongoDBNotReady.md) |
| `ChatappDeploymentReplicasUnavailable` | warning | [ChatappDeploymentReplicasUnavailable.md](ChatappDeploymentReplicasUnavailable.md) |
| `ChatappContainerOOMKilled` | warning | [ChatappContainerOOMKilled.md](ChatappContainerOOMKilled.md) |
| `ChatappContainerMemoryNearLimit` | warning | [ChatappContainerMemoryNearLimit.md](ChatappContainerMemoryNearLimit.md) |
| `ChatappPVCPending` | warning | [ChatappPVCPending.md](ChatappPVCPending.md) |
| `ChatappPVCAlmostFull` | warning | [ChatappPVCAlmostFull.md](ChatappPVCAlmostFull.md) |

## Ground rules for every incident

1. **Get the big picture first.** Run the health check before digging into one pod:
   ```bash
   python -m sre.health --namespace chat-app
   ```
2. **Don't fix the cluster by hand.** ArgoCD runs with `selfHeal: true`, so a `kubectl edit` or
   `kubectl scale` is reverted within minutes. Mitigate with kubectl if you must, but the real fix
   is a commit to this repo.
3. **Write it down.** Anything user-facing, or anything that took more than 30 minutes, gets a
   blameless postmortem in [`../postmortems/`](../postmortems/) using the
   [template](../postmortems/TEMPLATE.md).

## Useful commands

```bash
kubectl -n chat-app get pods -o wide
kubectl -n chat-app get events --sort-by=.lastTimestamp | tail -20
kubectl -n chat-app describe pod <pod>
kubectl -n chat-app logs <pod> --previous        # logs from the crashed container
kubectl -n argocd get application chatapp        # sync / health status
kubectl -n monitoring port-forward svc/kube-prometheus-stack-prometheus 9090   # Prometheus UI
```
