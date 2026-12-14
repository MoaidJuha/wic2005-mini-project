#!/usr/bin/env python3
"""End-to-end C5 + C6 integration test against the live Docker Compose stack."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request


PROM_URL = os.environ.get("TERAS_PROMETHEUS_URL", "http://127.0.0.1:9090")
API_URL = os.environ.get("TERAS_C4_API_URL", "http://127.0.0.1:5000")
EXPORTER_URL = os.environ.get("TERAS_EXPORTER_URL", "http://127.0.0.1:9101")
REMEDIATOR_URL = os.environ.get("TERAS_REMEDIATOR_URL", "http://127.0.0.1:9102")
CONTAINER_NAME = os.environ.get("TERAS_CONTAINER_NAME", "teras-hub")

NO_PROXY_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def load_dotenv(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        values[k.strip()] = v.strip()
    return values


def http_json(
    url: str,
    method: str = "GET",
    body: dict | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 6.0,
) -> tuple[int, dict | list | str]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req_headers = {"Accept": "application/json"}
    if body is not None:
        req_headers["Content-Type"] = "application/json"
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
    try:
        with NO_PROXY_OPENER.open(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
            try:
                return resp.status, json.loads(raw)
            except json.JSONDecodeError:
                return resp.status, raw
    except urllib.error.HTTPError as err:
        raw = err.read().decode("utf-8", errors="replace")
        try:
            return err.code, json.loads(raw)
        except json.JSONDecodeError:
            return err.code, raw


def prom_scalar(expr: str, default: float = 0.0) -> float:
    qs = urllib.parse.urlencode({"query": expr})
    status, payload = http_json(f"{PROM_URL}/api/v1/query?{qs}")
    if status != 200 or not isinstance(payload, dict) or payload.get("status") != "success":
        raise RuntimeError(f"Prometheus query failed for {expr}: {status} {payload}")
    res = payload["data"]["result"]
    if not res:
        return default
    return float(res[0]["value"][1])


def wait_until(desc: str, predicate, timeout: float = 90.0, interval: float = 1.5):
    deadline = time.monotonic() + timeout
    last_err = None
    while time.monotonic() < deadline:
        try:
            val = predicate()
            if val:
                return val
        except Exception as exc:  # noqa: BLE001
            last_err = exc
        time.sleep(interval)
    raise TimeoutError(f"Timed out waiting for: {desc} (last_err={last_err})")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("evidence/c5-c6/integration-results.json"))
    args = parser.parse_args()

    dotenv = load_dotenv(Path(".env"))
    reader_token = os.environ.get("TERAS_API_READER_TOKEN", dotenv.get("TERAS_API_READER_TOKEN", ""))
    remediator_token = os.environ.get("TERAS_API_REMEDIATOR_TOKEN", dotenv.get("TERAS_API_REMEDIATOR_TOKEN", ""))
    operator_token = os.environ.get("TERAS_API_OPERATOR_TOKEN", dotenv.get("TERAS_API_OPERATOR_TOKEN", ""))
    if not reader_token or not remediator_token:
        raise RuntimeError("Missing TERAS_API_*_TOKEN values in environment or .env")

    report: dict = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "passed": False,
    }

    print("[1/4] Waiting for teras-network, teras-remediator, and protected teras-api targets...")
    wait_until("lab ready", lambda: (http_json(f"{EXPORTER_URL}/health")[1] or {}).get("lab_ready"), timeout=90)
    wait_until(
        "C6-protected port 5000 API healthy",
        lambda: (http_json(f"{API_URL}/health")[1] or {}).get("security_enabled") is True,
        timeout=30,
    )

    def all_targets_up():
        st, payload = http_json(f"{PROM_URL}/api/v1/targets")
        if st != 200 or not isinstance(payload, dict):
            return False
        active = {t["labels"]["job"]: t["health"] for t in payload["data"]["activeTargets"]}
        return (
            active.get("teras-network") == "up"
            and active.get("teras-remediator") == "up"
            and active.get("teras-api") == "up"
        )

    wait_until("all 3 Prometheus targets up", all_targets_up, timeout=45)
    wait_until("teras_acl_compliant == 1", lambda: prom_scalar("teras_acl_compliant", 0.0) == 1.0, timeout=45)

    _, rem_health = http_json(f"{REMEDIATOR_URL}/health")
    if not isinstance(rem_health, dict) or rem_health.get("config", {}).get("mode") != "api":
        raise RuntimeError(f"Expected remediator mode=api, got {rem_health}")

    print("[2/4] Exercising C6 API controls and confirming Prometheus scrapes attack telemetry...")
    s_unauth, _ = http_json(f"{API_URL}/api/v1/acl", method="POST", body={"backend": "static", "port": 8081})
    s_forged, _ = http_json(
        f"{API_URL}/api/v1/acl",
        method="POST",
        body={"backend": "static", "port": 8081},
        headers={"Authorization": f"Bearer {secrets.token_urlsafe(24)}"},
    )
    s_reader_post, _ = http_json(
        f"{API_URL}/api/v1/acl",
        method="POST",
        body={"backend": "static", "port": 8081},
        headers={"Authorization": f"Bearer {reader_token}"},
    )
    s_reader_get, _ = http_json(
        f"{API_URL}/api/v1/acl?backend=static",
        headers={"Authorization": f"Bearer {reader_token}"},
    )
    if (s_unauth, s_forged, s_reader_post, s_reader_get) != (401, 401, 403, 200):
        raise RuntimeError(f"Unexpected C6 API responses: {(s_unauth, s_forged, s_reader_post, s_reader_get)}")

    wait_until(
        "Prometheus scrapes teras_api_auth_failures_total >= 3",
        lambda: prom_scalar("sum(teras_api_auth_failures_total)", 0.0) >= 3.0,
        timeout=30,
    )
    auth_failures_scraped = int(prom_scalar("sum(teras_api_auth_failures_total)", 0.0))

    print("[3/4] Injecting ACL drift and verifying C5 Remediator fixes via authenticated C6 API...")
    state_raw = subprocess.check_output(
        ["docker", "exec", CONTAINER_NAME, "cat", "/var/run/teras-hub/state.json"],
        text=True,
        timeout=10,
    )
    sensor_pid = int(json.loads(state_raw)["nodes"]["sensor"])

    t_inject = time.monotonic()
    subprocess.run(
        ["docker", "exec", CONTAINER_NAME, "mnexec", "-a", str(sensor_pid), "nft", "delete", "table", "inet", "teras_c3"],
        check=True,
        timeout=10,
    )
    wait_until("drift detected", lambda: prom_scalar("teras_acl_compliant", 1.0) == 0.0, timeout=25, interval=1.0)
    wait_until(
        "remediator succeeds via API",
        lambda: prom_scalar('teras_remediation_attempts_total{result="success"}', 0.0) >= 1.0,
        timeout=60,
        interval=1.0,
    )
    wait_until(
        "Prometheus confirms authenticated POST /api/v1/acl 200",
        lambda: prom_scalar('teras_api_requests_total{method="POST",path="/api/v1/acl",status="200"}', 0.0) >= 1.0,
        timeout=25,
        interval=1.0,
    )
    wait_until("teras_acl_compliant == 1", lambda: prom_scalar("teras_acl_compliant", 0.0) == 1.0, timeout=25, interval=1.0)
    recovery_sec = round(time.monotonic() - t_inject, 3)

    print("[4/4] Capturing audit logs and verifying zero secret leakage...")
    out_dir = args.output.parent
    out_dir.mkdir(parents=True, exist_ok=True)
    rem_audit = out_dir / "remediation-audit.jsonl"
    sec_audit = out_dir / "security-audit.jsonl"
    subprocess.run(["docker", "cp", f"{CONTAINER_NAME}:/var/log/teras-hub/remediation-audit.jsonl", str(rem_audit)], check=True)
    subprocess.run(["docker", "cp", f"{CONTAINER_NAME}:/var/log/teras-hub/security-audit.jsonl", str(sec_audit)], check=True)

    combined_logs = rem_audit.read_text(encoding="utf-8") + sec_audit.read_text(encoding="utf-8")
    secrets_to_check = [v for v in (reader_token, operator_token, remediator_token) if v]
    if any(tok in combined_logs for tok in secrets_to_check):
        raise RuntimeError("Secret token leaked into audit logs!")

    scan_proc = subprocess.run([sys.executable, "security/check_secrets.py", "--path", "."], capture_output=True, text=True)
    if scan_proc.returncode != 0:
        raise RuntimeError(f"Secret scan failed:\n{scan_proc.stdout}\n{scan_proc.stderr}")

    report.update(
        {
            "remediation_mode": "api",
            "api_security_checks": {
                "unauthenticated_post": s_unauth,
                "forged_token_post": s_forged,
                "reader_post": s_reader_post,
                "reader_get": s_reader_get,
                "prometheus_auth_failures_total": auth_failures_scraped,
            },
            "closed_loop_via_api": {
                "recovery_time_sec": recovery_sec,
                "remediation_success_count": int(prom_scalar('teras_remediation_attempts_total{result="success"}')),
                "api_post_200_count": int(prom_scalar('teras_api_requests_total{method="POST",path="/api/v1/acl",status="200"}')),
                "cctv_blocked_after_fix": int(prom_scalar('teras_security_probe_blocked{source="cctv",target="sensor",port="8080"}')),
            },
            "secret_hygiene": {
                "audit_log_raw_token_leaks": 0,
                "repo_secret_scan_exit_code": scan_proc.returncode,
            },
            "passed": True,
        }
    )
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
