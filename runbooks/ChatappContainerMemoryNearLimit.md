# ChatappContainerMemoryNearLimit

**Severity:** warning
**Meaning:** A container's working-set memory has been above 90% of its limit for 10+ minutes.
Nothing has broken yet. This is the early warning before
[ChatappContainerOOMKilled](ChatappContainerOOMKilled.md).

## Triage
```promql
# Usage vs limit for the alerting container
container_memory_working_set_bytes{namespace="chat-app", pod="<pod>", container="<container>"}
kube_pod_container_resource_limits{namespace="chat-app", pod="<pod>", container="<container>", resource="memory"}
```
Look at the last 24 hours: is usage **flat** (limit too low) or **climbing** (leak)?

## Fix
- **Flat:** raise the limit in `values.yaml`. A good rule of thumb is a limit about 30% above the
  steady-state peak.
- **Climbing:** a restart buys time (`kubectl -n chat-app rollout restart deploy/<name>`), but
  file a bug. The alert will come back.
- **MongoDB:** WiredTiger's cache grows to use available memory by design. If this fires for
  `mongodb`, set `--wiredTigerCacheSizeGB` explicitly, below the container limit.
