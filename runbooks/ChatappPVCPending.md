# ChatappPVCPending

**Severity:** warning
**Meaning:** A PersistentVolumeClaim in `chat-app` has been `Pending` for 5+ minutes. In practice
this is `mongodb-storage-mongodb-0`, so MongoDB can't start.

## Triage
```bash
kubectl -n chat-app get pvc
kubectl -n chat-app describe pvc <pvc>        # Events say why it's not binding
kubectl get storageclass
kubectl -n kube-system get pods -l app.kubernetes.io/name=aws-ebs-csi-driver
```

## Diagnose
| Event / symptom | Cause |
|---|---|
| `waiting for first consumer to be created` | Normal with `WaitForFirstConsumer`. The pod isn't scheduled yet; look at the pod instead |
| `no persistent volumes available` / no provisioner | StorageClass missing, or the EBS CSI driver isn't installed |
| `failed to provision volume ... UnauthorizedOperation` | EBS CSI driver's IAM role / Pod Identity is missing `ec2:CreateVolume` |
| CSI controller pods crash-looping or rejected | A Kyverno policy blocking the driver's own pods |

## Fix
- **No StorageClass:** apply `argocd/storageclass.yaml` (gp3).
- **No driver or IAM:** reinstall the EBS CSI add-on and its Pod Identity association. These were
  installed by hand, not in Terraform (a known gap), so a fresh `terraform apply` won't restore
  them. Codifying them is the permanent fix.
- **Kyverno blocking platform pods:** exclude platform namespaces (`kube-system` etc.) in the
  policy, as was done in commit `a18f68b`.

## Known causes in this project
Both "no driver" and "Kyverno blocked the storage provisioner" happened while building this
platform. See the README's "Real bugs found and fixed".
