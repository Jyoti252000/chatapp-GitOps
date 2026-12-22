# ChatappContainerOOMKilled

**Severity:** warning
**Meaning:** A container hit its memory limit, was killed by the kernel (exit 137), and restarted
in the last 10 minutes.

## Impact
Each OOM kill drops in-flight requests and websocket connections. Repeated OOMs turn into
`ChatappPodCrashLooping`.

## Triage
```bash
kubectl -n chat-app describe pod <pod> | grep -A5 "Last State"
kubectl -n chat-app top pod <pod> --containers
```
In Prometheus, look at the memory trend before the kill:
```promql
container_memory_working_set_bytes{namespace="chat-app", pod="<pod>", container!=""}
```

## Diagnose
- **Sudden spike right after a deploy:** likely a regression in the new version (leak or larger cache).
- **Slow climb over hours:** memory leak, for example websocket connections or listeners not cleaned up.
- **Flat, close to the limit:** the limit is simply too low for normal load.

Current limits (`values.yaml`): backend 256Mi, frontend 128Mi, mongodb 512Mi.

## Fix
- **Regression:** revert the image bump in this repo and let ArgoCD sync.
- **Limit too low:** raise `resources.limits.memory` in `values.yaml` and commit. Keep requests
  honest too, so the scheduler doesn't overpack nodes.
- **Leak:** mitigate by raising the limit or restarting (`kubectl rollout restart`), then open a
  bug against `full-stack_chatApp` with the memory graph attached.
