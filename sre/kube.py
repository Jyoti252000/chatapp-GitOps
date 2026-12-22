"""Thin, read-only wrapper around kubectl.

Only `get`, `logs` and `describe` style reads are exposed. Arguments are passed as a
list (never through a shell) and resource names are validated, so a value coming from
an AI agent or a user can't inject extra kubectl flags or shell commands.
"""
from __future__ import annotations

import json
import re
import subprocess

# RFC 1123 names as used for namespaces, pods, containers, deployments, PVCs.
_NAME_RE = re.compile(r"^[a-z0-9]([-a-z0-9.]{0,251}[a-z0-9])?$")

DEFAULT_TIMEOUT_S = 30


class KubectlError(RuntimeError):
    pass


def validate_name(value: str, what: str = "name") -> str:
    if not isinstance(value, str) or not _NAME_RE.match(value):
        raise ValueError(f"invalid Kubernetes {what}: {value!r}")
    return value


def run(args: list[str], timeout: int = DEFAULT_TIMEOUT_S) -> str:
    """Run kubectl with the given arguments and return stdout."""
    try:
        proc = subprocess.run(
            ["kubectl", *args],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except FileNotFoundError as exc:
        raise KubectlError("kubectl not found on PATH") from exc
    except subprocess.TimeoutExpired as exc:
        raise KubectlError(f"kubectl timed out after {timeout}s") from exc
    if proc.returncode != 0:
        raise KubectlError(proc.stderr.strip() or f"kubectl exited with {proc.returncode}")
    return proc.stdout


def get_json(kind: str, namespace: str) -> list[dict]:
    """`kubectl get <kind> -n <namespace> -o json` -> list of items."""
    validate_name(namespace, "namespace")
    if not re.match(r"^[a-z]+(\.[a-z0-9.]+)?$", kind):
        raise ValueError(f"invalid resource kind: {kind!r}")
    return json.loads(run(["get", kind, "-n", namespace, "-o", "json"])).get("items", [])


def logs(pod: str, namespace: str, container: str | None = None,
         previous: bool = False, tail: int = 100) -> str:
    validate_name(pod, "pod")
    validate_name(namespace, "namespace")
    tail = max(1, min(int(tail), 1000))
    args = ["logs", pod, "-n", namespace, f"--tail={tail}"]
    if container:
        args += ["-c", validate_name(container, "container")]
    if previous:
        args.append("--previous")
    return run(args)


def describe_pod(pod: str, namespace: str) -> str:
    validate_name(pod, "pod")
    validate_name(namespace, "namespace")
    return run(["describe", "pod", pod, "-n", namespace])
