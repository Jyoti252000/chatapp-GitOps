# ChatappDeploymentReplicasUnavailable

**Severity:** warning
**Meaning:** A Deployment (`backend` or `frontend`) has had fewer available replicas than desired
for 5+ minutes.

## Impact
With `replicaCount: 1` (the default), one unavailable replica means the service is **down**.
Treat it as critical until you confirm another replica is serving.

## Triage
```bash
kubectl -n chat-app get deploy
kubectl -n chat-app rollout status deploy/<name> --timeout=10s
kubectl -n chat-app get pods -l app=<name>
kubectl -n chat-app describe pod <pod>
```

## Diagnose
| Pod state | Cause | Go to |
|---|---|---|
| `CrashLoopBackOff` | App crashing | [ChatappPodCrashLooping](ChatappPodCrashLooping.md) |
| `ImagePullBackOff` / `ErrImagePull` | Tag not in ECR, or node IAM can't pull | Check the tag in `values.yaml` exists in ECR |
| `Pending` | Not enough node capacity, or a Kyverno policy blocked the pod | `describe pod` and `kubectl get events` |
| `Running` but not `Ready` | Readiness probe on `/health` failing | `kubectl logs`; is MongoDB reachable? |
| No pod created at all | Kyverno admission rejection | `kubectl -n chat-app get events \| grep -i kyverno` |

## Fix
- **Bad image tag:** CI writes the tag. Check the latest successful pipeline run in
  `full-stack_chatApp`, then fix the tag in `values.yaml` or revert the bump commit.
- **Kyverno rejection:** the chart change broke a policy (root user, missing limits, `:latest` tag).
  Fix the chart, not the policy.
- **Capacity:** scale the node group in Terraform (`terraform/eks.tf`), not in the console.
