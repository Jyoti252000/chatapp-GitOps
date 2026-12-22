"""Minimal read-only Prometheus HTTP API client (standard library only).

Point it at Prometheus with PROMETHEUS_URL (default http://localhost:9090), e.g. after
    kubectl -n monitoring port-forward svc/kube-prometheus-stack-prometheus 9090
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request

DEFAULT_URL = "http://localhost:9090"
TIMEOUT_S = 15


class PrometheusError(RuntimeError):
    pass


def base_url() -> str:
    return os.environ.get("PROMETHEUS_URL", DEFAULT_URL).rstrip("/")


def _get(path: str, params: dict | None = None) -> dict:
    url = f"{base_url()}{path}"
    if params:
        url += "?" + urllib.parse.urlencode(params)
    try:
        with urllib.request.urlopen(url, timeout=TIMEOUT_S) as resp:  # noqa: S310 (fixed scheme from config)
            body = json.load(resp)
    except urllib.error.HTTPError as exc:
        try:
            detail = json.load(exc).get("error", exc.reason)
        except Exception:  # noqa: BLE001
            detail = exc.reason
        raise PrometheusError(f"Prometheus returned HTTP {exc.code}: {detail}") from exc
    except (urllib.error.URLError, TimeoutError) as exc:
        raise PrometheusError(f"cannot reach Prometheus at {base_url()}: {exc}") from exc
    if body.get("status") != "success":
        raise PrometheusError(body.get("error", "query failed"))
    return body["data"]


def query(promql: str) -> list[dict]:
    """Instant query. Returns [{"labels": {...}, "value": "..."}]."""
    if not promql or len(promql) > 2000:
        raise ValueError("PromQL must be 1-2000 characters")
    data = _get("/api/v1/query", {"query": promql})
    if data.get("resultType") == "scalar":
        return [{"labels": {}, "value": data["result"][1]}]
    return [{"labels": r.get("metric", {}), "value": r.get("value", [None, None])[1]}
            for r in data.get("result", [])]


def firing_alerts() -> list[dict]:
    """Alerts currently pending or firing in Prometheus."""
    return [
        {
            "alertname": a.get("labels", {}).get("alertname"),
            "state": a.get("state"),
            "severity": a.get("labels", {}).get("severity"),
            "labels": a.get("labels", {}),
            "summary": a.get("annotations", {}).get("summary"),
            "runbook_url": a.get("annotations", {}).get("runbook_url"),
            "active_since": a.get("activeAt"),
        }
        for a in _get("/api/v1/alerts").get("alerts", [])
    ]
