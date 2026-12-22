# ChatappPVCAlmostFull

**Severity:** warning
**Meaning:** A volume in `chat-app` (in practice MongoDB's 5Gi gp3 volume) has had less than 15%
free space for 10+ minutes.

## Impact
None yet. But when the disk fills, MongoDB refuses writes and can shut down, which causes a full
outage ([ChatappMongoDBNotReady](ChatappMongoDBNotReady.md)).

## Triage
```promql
kubelet_volume_stats_available_bytes{namespace="chat-app"} / kubelet_volume_stats_capacity_bytes{namespace="chat-app"}
predict_linear(kubelet_volume_stats_available_bytes{namespace="chat-app"}[6h], 24*3600) < 0
```
The second query tells you whether the disk will fill within 24 hours at the current rate.
```bash
kubectl -n chat-app exec mongodb-0 -- du -sh /data/db
```

## Fix: expand the volume (no downtime on gp3)
1. Confirm the StorageClass allows it: `kubectl get sc gp3 -o jsonpath='{.allowVolumeExpansion}'`
2. Patch the PVC (StatefulSet volumeClaimTemplates can't be edited in place):
   ```bash
   kubectl -n chat-app patch pvc mongodb-storage-mongodb-0 \
     -p '{"spec":{"resources":{"requests":{"storage":"10Gi"}}}}'
   ```
3. Update `mongodb.persistence.size` in `values.yaml` to match, so new clusters get the same size.
4. Watch it resize: `kubectl -n chat-app get pvc -w`

**Never delete the PVC or the pod's data directory to free space.**
