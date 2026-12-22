# Postmortem: Backend permanently loses MongoDB after a DNS lookup fails at startup

> Blameless postmortem, written up after the fact from the build log.

| | |
|---|---|
| **Date** | August 2026 (Phase 1 smoke test on `kind`, commit `ef07b79`) |
| **Environment** | Local test cluster (kind) |
| **Severity** | SEV2 equivalent: the affected backend pod could never serve requests |
| **Detected by** | Manual smoke test |
| **Status** | Resolved |

## Summary
When the backend started at the same moment as (or before) MongoDB, its first attempt to resolve
the `mongodb` Service name failed (a DNS race seen with the Alpine/musl base image). The backend
tried to connect **only once**, so that pod stayed broken for its whole life, even after MongoDB
and DNS were healthy. The pod looked `Running`, so nothing restarted it.

## Root cause
1. Kubernetes starts all pods in a release at once. There is no ordering between `backend` and
   `mongodb`.
2. At startup the backend's first lookup of `mongodb` could fail (Service DNS not resolvable yet,
   plus musl's resolver behaviour on Alpine).
3. `db.js` called `mongoose.connect()` once, with no retry. A transient failure became permanent.
4. **Why didn't Kubernetes fix it?** The process stayed alive, so it wasn't restarted. The
   readiness/liveness probes weren't tied to database connectivity.

## Resolution
Retry logic added to `backend/src/lib/db.js` in `full-stack_chatApp`: 5 attempts, 3 seconds apart.
If all attempts fail the process exits, so Kubernetes restarts the pod instead of leaving it broken.

## Lessons
- **Fail loudly.** A process that's alive but useless is worse than one that crashes. A crash is
  visible and self-heals.
- **Dependencies are never guaranteed at startup** in Kubernetes. Every client must retry.

## Action items
| Action | Type | Status |
|---|---|---|
| Retry MongoDB connection with backoff; exit after N failures | prevent | Done |
| Alert on crash loops and unavailable replicas | detect | Done (`ChatappPodCrashLooping`, `ChatappDeploymentReplicasUnavailable`) |
| Make `/health` (readiness) report database connectivity, so traffic isn't sent to a pod that can't reach MongoDB | detect | Open |
