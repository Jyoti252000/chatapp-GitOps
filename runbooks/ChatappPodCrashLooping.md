# ChatappPodCrashLooping

**Severity:** critical
**Meaning:** A container in `chat-app` is in `CrashLoopBackOff`: it keeps exiting, and Kubernetes
waits longer between each restart.

## Impact
- **backend**: logins and messages fail for every user if it's the only replica.
- **frontend**: the site doesn't load.
- **mongodb**: see [ChatappMongoDBNotReady](ChatappMongoDBNotReady.md). The backend fails too.

## Triage (first 5 minutes)
```bash
python -m sre.health --namespace chat-app
kubectl -n chat-app get pods
kubectl -n chat-app describe pod <pod>              # Last State, Exit Code, Events
kubectl -n chat-app logs <pod> --previous --tail=100
```
Then answer: **did something change?**
```bash
kubectl -n argocd get application chatapp -o jsonpath='{.status.sync.revision}{"\n"}'
git log --oneline -5 -- helm/chatapp/
```
If the crash started right after a sync, **roll back first and debug after** (see Fix).

## Diagnose by exit code / last state
| What you see | Likely cause |
|---|---|
| `OOMKilled` / exit 137 | Memory limit too low. See [ChatappContainerOOMKilled](ChatappContainerOOMKilled.md). |
| Exit 1, app error in `--previous` logs | Bad config or secret, or a dependency (MongoDB) unreachable at startup. |
| `Error: secret "..." not found` in events | External Secrets hasn't synced. Check `kubectl -n chat-app get externalsecret`. |
| Liveness probe failed in events | The app is healthy but slow; the probe is too strict. |
| `MongooseServerSelectionError` / auth failed | MongoDB down, wrong `MONGODB_URI`, or a password that breaks the URI. |

## Fix
- **Bad release:** revert the commit in this repo (`git revert <sha>`, then push). ArgoCD syncs the
  previous version. Don't `kubectl rollout undo`, because self-heal will put the bad version back.
- **Config or secret:** fix the value in AWS Secrets Manager or `values.yaml`, then restart the pod:
  `kubectl -n chat-app rollout restart deploy/backend`.
- **Probe too strict:** raise `initialDelaySeconds` or `timeoutSeconds` in the chart and commit.

## Known causes in this project
- Liveness probe on MongoDB had no `timeoutSeconds`, so a healthy pod was killed repeatedly.
- Backend had no MongoDB connect retry, so a one-off Alpine/musl DNS race at startup broke the pod
  until retry logic was added. See [postmortem](../postmortems/alpine-dns-race.md).
- A generated MongoDB password containing `/` corrupted the connection string. See
  [postmortem](../postmortems/mongodb-password-uri.md).

## Escalate
If the crash isn't explained by the logs within 30 minutes, or more than one service is down,
page the service owner and open an incident channel.
