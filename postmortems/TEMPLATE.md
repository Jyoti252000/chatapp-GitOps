# Postmortem: <short title>

> Blameless: this document is about systems and processes, not people.

| | |
|---|---|
| **Date** | YYYY-MM-DD |
| **Environment** | prod / staging / test cluster (kind, EKS) |
| **Severity** | SEV1 (outage) / SEV2 (degraded) / SEV3 (no user impact) |
| **Duration** | from first symptom to recovery |
| **Detected by** | alert name / user report / CI / manual testing |
| **Status** | Resolved / Action items open |

## Summary
Two or three sentences: what broke, who was affected, how it was fixed.

## Impact
What users or other teams experienced. Numbers if you have them (error rate, minutes down).

## Timeline
| Time | Event |
|---|---|
| | First symptom |
| | Detected |
| | Mitigated |
| | Resolved |

## Root cause
The technical chain of events. Keep asking "why?" until you reach something you can fix.

## Detection
How did we find out? How could we have found out sooner (which alert was missing)?

## Resolution
What fixed it, with the commit or PR.

## What went well / what didn't

## Action items
| Action | Type (prevent / detect / mitigate) | Status |
|---|---|---|
