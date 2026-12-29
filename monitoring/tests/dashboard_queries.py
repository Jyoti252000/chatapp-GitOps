"""Turn every Grafana dashboard query into a recording rule so `promtool check rules`
can validate its PromQL syntax.

    python monitoring/tests/dashboard_queries.py > /tmp/dashboard-rules.yaml
    promtool check rules /tmp/dashboard-rules.yaml
"""
import json
import sys
from pathlib import Path

import yaml

DASHBOARD = Path(__file__).resolve().parents[2] / "helm" / "chatapp" / "files" / "grafana-dashboard.json"

dashboard = json.loads(DASHBOARD.read_text(encoding="utf-8"))
rules = [
    {"record": f"dashboard:panel{p['id']}_{t['refId'].lower()}", "expr": t["expr"]}
    for p in dashboard["panels"] if p["type"] != "row"
    for t in p["targets"]
]
yaml.safe_dump({"groups": [{"name": "dashboard-query-syntax", "rules": rules}]},
               sys.stdout, sort_keys=False)
