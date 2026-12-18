#!/usr/bin/env python3
"""End-to-end C5 verification against the live Teras Hub Docker Compose stack."""

from __future__ import annotations

import argparse
import base64
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request


PROM_URL = os.environ.get("TERAS_PROMETHEUS_URL", "http://127.0.0.1:9090")
AM_URL = os.environ.get("TERAS_ALERTMANAGER_URL", "http://127.0.0.1:9093")
GRAFANA_URL = os.environ.get("TERAS_GRAFANA_URL", "http://127.0.0.1:3000")
EXPORTER_URL = os.environ.get("TERAS_EXPORTER_URL", "http://127.0.0.1:9101")
REMEDIATOR_URL = os.environ.get("TERAS_REMEDIATOR_URL", "http://127.0.0.1:9102")
CONTAINER_NAME = os.environ.get("TERAS_CONTAINER_NAME", "teras-hub")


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


NO_PROXY_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def http_json(
    url: str,
    method: str = "GET",
    body: dict | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 5.0,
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
        return err.code, raw


def prom_query(expr: str) -> list[dict]:
    qs = urllib.parse.urlencode({"query": expr})
    status, payload = http_json(f"{PROM_URL}/api/v1/query?{qs}")
    if status != 200 or not isinstance(payload, dict) or payload.get("status") != "success":
        raise RuntimeError(f"Prometheus query failed for {expr}: {status} {payload}")
    return payload["data"]["result"]


def prom_scalar(expr: str, default: float = 0.0) -> float:
    res = prom_query(expr)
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


def docker_exec(*args: str) -> str:
    proc = subprocess.run(
        ["docker", "exec", CONTAINER_NAME, *args],
        capture_output=True,
        text=True,
        check=True,
        timeout=15,
    )
    return proc.stdout


def get_lab_state() -> dict:
    raw = docker_exec("cat", "/var/run/teras-hub/state.json")
    return json.loads(raw)


def delete_sensor_nft_table(sensor_pid: int) -> None:
    docker_exec("mnexec", "-a", str(sensor_pid), "nft", "delete", "table", "inet", "teras_c3")


def restore_sensor_acl_manual(sensor_pid: int, port: int = 8080) -> None:
    docker_exec("python3", "access-control/acl.py", "apply", "static", "--sensor-pid", str(sensor_pid), "--port", str(port))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("evidence/c5/c5-results.json"))
    args = parser.parse_args()

    dotenv = load_dotenv(Path(".env"))
    gf_user = os.environ.get("GRAFANA_ADMIN_USER", dotenv.get("GRAFANA_ADMIN_USER", "admin"))
    gf_pass = os.environ.get("GRAFANA_ADMIN_PASSWORD", dotenv.get("GRAFANA_ADMIN_PASSWORD", "teras-local-dev"))
    gf_auth = base64.b64encode(f"{gf_user}:{gf_pass}".encode("utf-8")).decode("ascii")

    report: dict = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "scenarios": {},
        "passed": False,
    }

    # Ensure clean starting state for remediator
    http_json(f"{REMEDIATOR_URL}/admin/reset-circuit-breaker", method="POST", body={"reason": "test_c5_start"})

    # ------------------------------------------------------------------
    # Scenario 1: Stack readiness & live telemetry verification
    # ------------------------------------------------------------------
    print("[Scenario 1] Verifying live lab, Prometheus targets, Alertmanager, and Grafana...")
    wait_until("lab ready + exporter healthy", lambda: http_json(f"{EXPORTER_URL}/health")[1].get("lab_ready"), timeout=90)

    def targets_up():
        status, payload = http_json(f"{PROM_URL}/api/v1/targets")
        if status != 200 or not isinstance(payload, dict):
            return False
        active = {t["labels"]["job"]: t["health"] for t in payload["data"]["activeTargets"]}
        return active.get("teras-network") == "up" and active.get("teras-remediator") == "up"

    wait_until("Prometheus scraping teras-network and teras-remediator", targets_up, timeout=45)
    wait_until("teras_acl_compliant == 1 in Prometheus", lambda: prom_scalar("teras_acl_compliant", 0.0) == 1.0, timeout=45)

    am_status, _ = http_json(f"{AM_URL}/-/ready")
    gf_health_status, gf_health = http_json(f"{GRAFANA_URL}/api/health")
    gf_dash_status, gf_dash = http_json(
        f"{GRAFANA_URL}/api/dashboards/uid/teras-hub-overview",
        headers={"Authorization": f"Basic {gf_auth}"},
    )
    if am_status != 200 or gf_health_status != 200 or gf_dash_status != 200:
        raise RuntimeError(
            f"Stack health check failed: am={am_status}, gf_health={gf_health_status}, gf_dash={gf_dash_status}"
        )

    state = get_lab_state()
    sensor_pid = int(state["nodes"]["sensor"])
    intended_port = int(state.get("intended_port", 8080))

    ospf_sum = prom_scalar("sum(teras_ospf_neighbors_full)")
    v4_lat_ms = round(prom_scalar(f'teras_service_probe_latency_seconds{{family="ipv4",port="{intended_port}"}}') * 1000, 3)
    v6_lat_ms = round(prom_scalar(f'teras_service_probe_latency_seconds{{family="ipv6",port="{intended_port}"}}') * 1000, 3)
    cctv_blocked = prom_scalar(f'teras_security_probe_blocked{{source="cctv",target="sensor",port="{intended_port}"}}')
    up_interfaces = len([r for r in prom_query("teras_interface_up") if float(r["value"][1]) == 1.0])

    if ospf_sum < 6 or cctv_blocked != 1.0 or up_interfaces < 12:
        raise RuntimeError(
            f"Baseline telemetry assertion failed: ospf_sum={ospf_sum}, cctv_blocked={cctv_blocked}, up_if={up_interfaces}"
        )

    report["scenarios"]["1_telemetry_and_visualization"] = {
        "status": "PASS",
        "grafana_health": gf_health,
        "grafana_dashboard_title": gf_dash.get("dashboard", {}).get("title"),
        "up_interfaces_count": up_interfaces,
        "ospf_full_neighbors_total": int(ospf_sum),
        "door_to_sensor_ipv4_ms": v4_lat_ms,
        "door_to_sensor_ipv6_ms": v6_lat_ms,
        "cctv_blocked": int(cctv_blocked),
        "acl_compliant": 1,
    }
    print(f"  PASS: {report['scenarios']['1_telemetry_and_visualization']}")

    # ------------------------------------------------------------------
    # Scenario 2: Fault Injection #1 -> Closed-loop auto-remediation
    # ------------------------------------------------------------------
    print("[Scenario 2] Injecting sensor ACL drift #1 and measuring closed-loop remediation...")
    t_inject = time.monotonic()
    delete_sensor_nft_table(sensor_pid)

    wait_until("Prometheus detects teras_acl_compliant == 0", lambda: prom_scalar("teras_acl_compliant", 1.0) == 0.0, timeout=25, interval=1.0)
    t_detected = round(time.monotonic() - t_inject, 3)

    wait_until(
        "Remediator completes attempt #1",
        lambda: prom_scalar('teras_remediation_attempts_total{result="success"}', 0.0) >= 1.0,
        timeout=60,
        interval=1.0,
    )
    wait_until("Prometheus confirms teras_acl_compliant == 1", lambda: prom_scalar("teras_acl_compliant", 0.0) == 1.0, timeout=25, interval=1.0)
    t_recovered = round(time.monotonic() - t_inject, 3)

    # Wait until SensorACLDrift alert resolves cleanly so Scenario 3 starts from a clean alert edge
    def no_firing_drift():
        _, resp = http_json(f"{PROM_URL}/api/v1/alerts")
        alerts = resp.get("data", {}).get("alerts", []) if isinstance(resp, dict) else []
        return not any(a["labels"].get("alertname") in ("SensorACLDrift", "SensorAccessBypass") and a["state"] == "firing" for a in alerts)

    wait_until("Alertmanager/Prometheus clears firing drift alerts", no_firing_drift, timeout=30, interval=1.0)

    report["scenarios"]["2_closed_loop_remediation"] = {
        "status": "PASS",
        "detection_time_sec": t_detected,
        "full_recovery_time_sec": t_recovered,
        "remediation_success_count": int(prom_scalar('teras_remediation_attempts_total{result="success"}')),
        "cctv_blocked_after_fix": int(prom_scalar(f'teras_security_probe_blocked{{source="cctv",target="sensor",port="{intended_port}"}}')),
    }
    print(f"  PASS: {report['scenarios']['2_closed_loop_remediation']}")

    # ------------------------------------------------------------------
    # Scenario 3: Cooldown Guardrail (Drift #2 inside cooldown, then recovery)
    # ------------------------------------------------------------------
    print("[Scenario 3] Injecting drift #2 inside cooldown window to verify thrashing protection...")
    delete_sensor_nft_table(sensor_pid)

    wait_until(
        "Cooldown guardrail skips rapid retry (skipped_cooldown >= 1)",
        lambda: prom_scalar('teras_remediation_attempts_total{result="skipped_cooldown"}', 0.0) >= 1.0,
        timeout=45,
        interval=1.0,
    )
    skipped_cd = int(prom_scalar('teras_remediation_attempts_total{result="skipped_cooldown"}'))
    compliant_during_cd = int(prom_scalar("teras_acl_compliant", 1.0))

    wait_until(
        "After cooldown expires, remediation attempt #2 succeeds",
        lambda: prom_scalar('teras_remediation_attempts_total{result="success"}', 0.0) >= 2.0,
        timeout=75,
        interval=1.0,
    )
    wait_until("Prometheus confirms compliant after #2", lambda: prom_scalar("teras_acl_compliant", 0.0) == 1.0, timeout=25, interval=1.0)
    wait_until("Alert clears after #2", no_firing_drift, timeout=30, interval=1.0)

    report["scenarios"]["3_cooldown_guardrail"] = {
        "status": "PASS",
        "skipped_cooldown_count": skipped_cd,
        "acl_compliant_held_at_zero_during_cooldown": compliant_during_cd == 0,
        "remediation_success_count_after_cooldown": int(prom_scalar('teras_remediation_attempts_total{result="success"}')),
    }
    print(f"  PASS: {report['scenarios']['3_cooldown_guardrail']}")

    # ------------------------------------------------------------------
    # Scenario 4: Circuit Breaker Guardrail (Drift #3 trips max retries)
    # ------------------------------------------------------------------
    print("[Scenario 4] Injecting persistent drift #3 to verify max-retry circuit breaker...")
    delete_sensor_nft_table(sensor_pid)

    wait_until(
        "Circuit breaker trips open (teras_remediation_circuit_breaker_open == 1)",
        lambda: prom_scalar("teras_remediation_circuit_breaker_open", 0.0) == 1.0,
        timeout=60,
        interval=1.0,
    )
    # Confirm network stays untouched (still non-compliant) for 10s while breaker is open
    time.sleep(10)
    compliant_while_open = int(prom_scalar("teras_acl_compliant", 1.0))
    success_count_while_open = int(prom_scalar('teras_remediation_attempts_total{result="success"}'))
    if compliant_while_open != 0 or success_count_while_open != 2:
        raise RuntimeError(
            f"Circuit breaker failed to halt remediation: compliant={compliant_while_open}, success={success_count_while_open}"
        )

    # Restore cleanly for operator sign-off
    restore_sensor_acl_manual(sensor_pid, intended_port)
    http_json(f"{REMEDIATOR_URL}/admin/reset-circuit-breaker", method="POST", body={"reason": "test_c5_cleanup"})
    wait_until("System returns to compliant after manual restore + reset", lambda: prom_scalar("teras_acl_compliant", 0.0) == 1.0, timeout=25, interval=1.0)

    report["scenarios"]["4_circuit_breaker_guardrail"] = {
        "status": "PASS",
        "circuit_breaker_tripped": True,
        "acl_compliant_remained_zero_while_open": True,
        "remediation_success_count_capped_at": success_count_while_open,
        "restored_and_reset_cleanly": True,
    }
    print(f"  PASS: {report['scenarios']['4_circuit_breaker_guardrail']}")

    report["passed"] = True
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"\nALL C5 SCENARIOS PASSED -> {args.output}")


if __name__ == "__main__":
    main()
