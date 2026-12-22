# Postmortem: Backend can't connect to MongoDB because the generated password breaks the connection URI

> Blameless postmortem, written up after the fact from the build log.

| | |
|---|---|
| **Date** | During the platform build, Aug–Sep 2026 |
| **Environment** | Test cluster (pre-production) |
| **Severity** | SEV2 equivalent: backend unavailable, so no logins or messages |
| **Detected by** | Manual testing; backend pod not becoming Ready / restarting |
| **Status** | Resolved, with action items for detection |

## Summary
The MongoDB password was randomly generated with a character set (base64) that can include `/`.
The backend builds its connection string by putting the password into a URI
(`mongodb://user:PASSWORD@mongodb:27017/...`). When the password contained a `/`, the URI was
parsed wrongly, so the backend could never authenticate to MongoDB. The failure was intermittent:
it only happened when a generated password happened to contain `/`.

## Impact
The backend couldn't connect to the database, so signup, login and messaging all failed. MongoDB
itself was healthy, which made the cause less obvious.

## Root cause
1. `helm/chatapp/templates/backend.yaml` builds `MONGODB_URI` by inserting `$(MONGO_PASS)` directly
   into the URI, without percent-encoding.
2. In a URI, `/` (along with `:`, `@`, `?`, `#`, `%`) is a delimiter. A password like `ab/cd` ends
   the authority part early, so the driver sees a different host or password.
3. The password generator used base64, whose alphabet includes `/` and `+`.
4. **Why did it get past testing?** Earlier test runs happened to generate passwords without `/`.
   That made the bug non-deterministic.

## Detection
Found by hand, by reading the backend's connection errors in `kubectl logs`. No alert existed. With
the backend's retry logic (5 attempts, 3s apart in `db.js`), the pod exits after about 15 seconds
and Kubernetes restarts it. **`ChatappPodCrashLooping` would now page within about 2 minutes.**

## Resolution
Generate secrets with a URI-safe character set (hex) instead of base64, then let the MongoDB root
user be recreated with the new password.

## What went well / what didn't
- Went well: the error was visible in the backend logs; MongoDB data wasn't affected.
- Didn't: the failure depended on a random value, so it slipped through earlier runs; and there
  was no alert, so the only signal was manual testing.

## Action items
| Action | Type | Status |
|---|---|---|
| Generate secrets with a URI-safe alphabet (hex) | prevent | Done |
| Alert on CrashLoopBackOff in `chat-app` (`ChatappPodCrashLooping`) | detect | Done |
| Runbook entry for MongoDB auth / URI errors | mitigate | Done ([runbook](../runbooks/ChatappPodCrashLooping.md)) |
| Percent-encode the password in the backend (`encodeURIComponent`), or pass user/password as separate driver options instead of building a URI | prevent | Open |
