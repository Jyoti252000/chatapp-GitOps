# ChatappMongoDBNotReady

**Severity:** critical
**Meaning:** The `mongodb` StatefulSet has had fewer ready replicas than desired for 3+ minutes.
It runs a single replica, so this means **the database is down**.

## Impact
The backend can't read or write. Signups, logins and messages all fail. Expect
`ChatappPodCrashLooping` or readiness failures on the backend to follow.

## Triage
```bash
kubectl -n chat-app get pod mongodb-0 -o wide
kubectl -n chat-app describe pod mongodb-0          # Events: probe failures, scheduling, volume
kubectl -n chat-app logs mongodb-0 --tail=100
kubectl -n chat-app get pvc
```

## Diagnose
| What you see | Likely cause | Next step |
|---|---|---|
| Pod `Pending` and PVC `Pending` | Volume can't be provisioned | [ChatappPVCPending](ChatappPVCPending.md) |
| Pod `Pending`, PVC `Bound` | No node in the volume's AZ, or not enough CPU/memory | `describe pod` and check FailedScheduling |
| Readiness probe failing, logs look normal | `mongosh` ping slower than `timeoutSeconds` | Check node CPU; raise `timeoutSeconds` |
| `No space left on device` | Disk full | [ChatappPVCAlmostFull](ChatappPVCAlmostFull.md) |
| `OOMKilled` | Memory limit (512Mi) too low for the working set | [ChatappContainerOOMKilled](ChatappContainerOOMKilled.md) |
| Auth errors at init | `mongodb-secrets` missing or changed after the data dir was initialized | Check the ExternalSecret; the root user is only created on first start |

## Fix
- Probe or resources: change `helm/chatapp/templates/mongodb.yaml` or `values.yaml` and commit.
- Pod stuck after a node failure: `kubectl -n chat-app delete pod mongodb-0`. The StatefulSet recreates
  it and reattaches the same PVC (the data is safe).
- **Never delete the PVC** to "fix" MongoDB. That deletes all user data.

## Known limitation
MongoDB runs as a **single replica** (see README trade-offs), so any pod restart is an outage.
The real fix is a replica set or a managed database (Atlas / DocumentDB).
