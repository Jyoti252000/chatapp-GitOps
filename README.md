# chatapp-gitops

A production-style GitOps delivery platform on AWS EKS — built, tested, broken, and fixed end-to-end
by hand. This repo is the *platform* half of a two-repo project: it holds the Terraform, the Helm
chart, the ArgoCD Application definitions, the security policies, and the secrets-management setup
that deploy and run [`full-stack_chatApp`](https://github.com/Jyoti252000/full-stack_chatApp) — a
real-time MERN chat application — on Kubernetes.

## Why two repos

`full-stack_chatApp` owns the application code and its CI pipeline (test → build → scan → push to
ECR). `chatapp-gitops` (this repo) owns everything about *how the app runs* — infrastructure, the
Kubernetes manifests, and cluster-level policy. ArgoCD watches this repo, not the app repo. CI never
touches the cluster directly; it only produces a trustworthy artifact and records its version here.
That separation is deliberate — it's what makes this GitOps rather than "a script that runs
`kubectl apply`."

## Architecture

```mermaid
flowchart TD
    Dev[Developer] -->|git push| AppRepo[full-stack_chatApp]
    AppRepo -->|GitHub Actions| CI[CI: install, build, Trivy scan]
    CI -->|push scanned image| ECR[Amazon ECR]
    CI -->|bump image tag| GitOpsRepo[chatapp-gitops]

    GitOpsRepo -->|watched by| ArgoCD[ArgoCD]
    ArgoCD -->|sync| EKS[EKS Cluster]

    subgraph EKS Cluster
        Kyverno[Kyverno policies] -.enforces.-> Backend[Backend]
        Kyverno -.enforces.-> Frontend[Frontend]
        Kyverno -.enforces.-> Mongo[MongoDB StatefulSet]
        ExternalSecrets[External Secrets Operator] -->|syncs| K8sSecrets[K8s Secrets]
        K8sSecrets --> Backend
        K8sSecrets --> Mongo
        Backend <--> Mongo
        Frontend --> Backend
    end

    ExternalSecrets -->|reads| ASM[AWS Secrets Manager]
    ECR -->|pulled by nodes via IAM| EKS
    Prometheus[Prometheus + Grafana] -.scrapes.-> EKS

    style GitOpsRepo fill:#f9f,stroke:#333
    style EKS fill:#bbf,stroke:#333
```

## Stack

| Layer | Tool |
|---|---|
| Infrastructure as Code | Terraform (VPC, EKS, ECR, IAM) |
| Container orchestration | Kubernetes (AWS EKS) |
| Application packaging | Helm |
| GitOps delivery | ArgoCD |
| CI/CD | GitHub Actions |
| Image/IaC security scanning | Trivy |
| Policy enforcement | Kyverno |
| Secrets management | External Secrets Operator + AWS Secrets Manager |
| Monitoring | Prometheus + Grafana (kube-prometheus-stack) |

## Key design decisions — and the trade-offs I chose deliberately

Every one of these was a real decision, not a default. I'd rather list the honest trade-off than
pretend this is flawless — being able to explain *why* is the point.

- **Single NAT Gateway, not one per AZ.** Cheaper; the real production trade-off is that an AZ
  outage takes down egress for both private subnets. Documented, not hidden.
- **Single-replica MongoDB StatefulSet.** This is a portfolio project, not a production database —
  a real deployment would use a proper replica set or a managed service (Atlas/DocumentDB).
- **EKS API endpoint is publicly accessible** (`endpoint_public_access = true`, no CIDR
  restriction). Fine for a short-lived demo cluster; a real production cluster would restrict this
  or go private-only.
- **IAM user has `AdministratorAccess`**, not least-privilege. Acceptable trade-off for a solo
  learning AWS account; not how I'd set up a shared/production account (where I'd scope permissions
  per-service, same as the deliberately narrow `external-secrets-reader` IAM user this repo *does*
  use for Secrets Manager access).
- **No remote Terraform state backend** (local state only). A real team setup needs S3 + DynamoDB
  locking; skipped here since this is a single-operator project.
- **MongoDB runs as root.** The official Mongo image requires root at container start for
  volume-permission setup before it drops privileges internally — this is a documented, scoped
  Kyverno policy exception (`kyverno/require-non-root.yaml`), not an oversight.
- **ArgoCD, the EBS CSI driver, and the Prometheus/Grafana stack are installed imperatively**
  (`helm install` / raw `aws eks create-addon` commands), not yet expressed as Terraform resources.
  A real next step would be codifying these via Terraform's Helm provider so `terraform apply` alone
  reproduces the whole platform.

## Real bugs found and fixed along the way

This wasn't written once and left working. Each of these was found through actually running the
thing, not by inspection:

- MongoDB `Service` had a typo'd `targetPort` (27107 instead of 27017) in the original manifests
- Missing `timeoutSeconds` on MongoDB's probes caused a healthy pod to be killed repeatedly by an
  over-strict liveness check
- Backend had no retry logic on its MongoDB connection — a one-time Alpine/musl DNS race condition
  at container startup permanently broke the connection for that pod's lifetime until retry logic
  was added
- 3 real CRITICAL CVEs caught by CI on the first real pipeline run: an outdated OpenSSL (fixed by
  bumping the Node base image), a vulnerable `mongoose` version, and a CVE in `npm`'s own bundled
  `tar` dependency (fixed by explicitly upgrading `npm` in both Docker build stages)
- EKS cluster version `1.30` was fully deprecated by AWS between when the Terraform was written and
  when it was applied — no AMI available for new node groups, caught only at `terraform apply` time
- Cluster-wide Kyverno policies initially broke Kubernetes' own storage provisioner and the External
  Secrets Operator's own pods — fixed by scoping policy exclusions to platform namespaces
- A generated MongoDB password containing `/` silently corrupted an unescaped connection string —
  fixed by generating secrets with a URI-safe character set (hex instead of base64)

## Cost

Everything in this repo runs for **$0** until `terraform apply` provisions the EKS cluster
specifically (Phase 4). Rough running cost while the full cluster is up:

| Resource | Cost |
|---|---|
| EKS control plane | ~$0.10/hour |
| 2× `t3.medium` worker nodes | ~$0.08/hour combined |
| NAT Gateway | ~$0.045/hour + data |
| **Total** | **~$0.20–0.25/hour** |

The Terraform is written so the cluster can be `terraform destroy`'d and recreated on demand —
verified via AWS CLI after each teardown that EKS, the NAT Gateway, and all EC2 instances are
actually gone, not just assumed gone from Terraform's own output.

## Reliability: alerting, runbooks, incident response

Deploying the app is half the job. This part covers **running** it.

- **Alerting as code.** 7 Prometheus alerts ([`helm/chatapp/files/prometheus-rules.yaml`](helm/chatapp/files/prometheus-rules.yaml))
  cover crash loops, unavailable replicas, MongoDB down, OOM kills, memory pressure, and stuck or
  nearly full volumes. They ship as a `PrometheusRule` in the Helm chart, so ArgoCD deploys alerts
  alongside the app. The template is skipped on clusters without the Prometheus Operator.
- **Alerts are unit-tested.** [`monitoring/tests/alerts_test.yaml`](monitoring/tests/alerts_test.yaml)
  runs with `promtool test rules` in CI, with cases where each alert must and must not fire.
- **Every alert has a runbook.** Each alert's `runbook_url` points to a page in [`runbooks/`](runbooks/)
  with triage commands, a diagnosis table and a GitOps-safe fix. A test fails if any alert's
  runbook is missing.
- **Dashboard as code.** A "Chatapp / Service overview" Grafana dashboard
  ([`helm/chatapp/files/grafana-dashboard.json`](helm/chatapp/files/grafana-dashboard.json)) ships as a
  ConfigMap that Grafana's sidecar loads automatically: availability, firing alerts, restarts,
  MongoDB status, memory/CPU vs limits, volume usage, and stuck containers. Every alert's signal has
  a panel (a test enforces it), and CI checks every panel's PromQL with `promtool`.
- **Alert routing.** An `AlertmanagerConfig` ([`helm/chatapp/files/alertmanager-routing.yaml`](helm/chatapp/files/alertmanager-routing.yaml))
  pages `#chatapp-oncall` for critical alerts (10s wait, repeat hourly) and batches warnings to
  `#chatapp-alerts`. Inhibit rules page once for the root cause: when MongoDB is down, the
  backend's resulting crash-loop alerts are suppressed. The Slack webhook comes from AWS Secrets
  Manager via External Secrets. Off by default until that secret exists (`monitoring.alertRouting.enabled`).
- **Blameless postmortems** for real bugs hit while building this ([`postmortems/`](postmortems/)),
  each with prevent/detect/mitigate action items.
- **SRE tooling** ([`sre/`](sre/)): a `sre.health` CLI that reports what's broken in a namespace and
  links each problem to its runbook, plus an **MCP server** for AI-assisted incident triage, with
  read-only tools for health, logs, PromQL, firing alerts and runbooks.

```bash
python -m sre.health --namespace chat-app    # exit 0 healthy / 1 warning / 2 critical
```

### Verified end to end on a live cluster

All of this was run against kube-prometheus-stack on a local `kind` cluster running the real app:

- Prometheus loaded all 3 rule groups, and `ChatappPodCrashLooping` **fired on a real failure**: the
  backend was crash-looping with `MongoDB connection error: Authentication failed`. `sre.health`
  pointed straight at it, and `kubectl logs --previous` confirmed the cause in one step.
- Alertmanager **delivered the page** to the `#chatapp-oncall` route (captured with a stand-in
  webhook receiver), with the summary and the runbook link.
- Grafana auto-loaded the dashboard, and every panel returned live data except volume usage:
  kind's local-path storage doesn't report kubelet volume stats, while EBS on EKS does.
- Two real bugs found and fixed by the live run:
  - **Kyverno blocked the monitoring stack.** `require-resource-limits` rejected
    kube-prometheus-stack's install job. Fixed by excluding the `monitoring` platform namespace.
  - **A misleading alert label.** `ChatappDeploymentReplicasUnavailable` named the
    kube-state-metrics pod instead of the broken deployment, because the exporter adds its own
    `pod` label. Fixed by aggregating by workload. The unit tests now include those labels, and
    they fail against the old rules.

## Repo layout

```
terraform/          VPC, EKS, ECR, IAM — the infrastructure
helm/chatapp/        The application's Helm chart (incl. alerts, dashboard, alert routing)
argocd/               ArgoCD Application definition + StorageClass
kyverno/              Policy-as-code: no-root, resource limits required, no :latest tags
external-secrets/    SecretStore + ExternalSecret definitions (incl. Slack webhook)
monitoring/tests/    promtool unit tests for the alert rules
runbooks/            One runbook per alert
postmortems/         Blameless postmortems + template
sre/                 Health-check CLI and MCP triage server (Python)
tests/               pytest suite for sre/ and alert↔runbook consistency
```
