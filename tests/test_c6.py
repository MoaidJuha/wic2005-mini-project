#!/usr/bin/env python3
"""Before-vs-after C6 security verification against the live Teras Hub lab."""

from __future__ import annotations

import argparse
from contextlib import ExitStack
from datetime import datetime, timezone
import json
from pathlib import Path
import secrets
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
import time

from mininet.link import TCLink
from mininet.net import Mininet
import requests
from werkzeug.serving import make_server

REPO_ROOT = Path(__file__).resolve().parents[1]
ACCESS_CONTROL_DIR = REPO_ROOT / "access-control"
for path in (str(REPO_ROOT), str(ACCESS_CONTROL_DIR)):
    if path not in sys.path:
        sys.path.insert(0, path)

import acl  # noqa: E402
from security.api_guard import load_role_tokens  # noqa: E402
from security.c4_api_shim import create_app  # noqa: E402
from security.check_secrets import scan_directory  # noqa: E402
from topology.ipv6 import configure_ipv6, wait_for_ipv6  # noqa: E402
from topology.ospf import configure_ospf, stop_ospf  # noqa: E402
from topology.underlay import build_underlay, configure_underlay  # noqa: E402
from topology.vxlan import build_tenant_hosts, configure_vxlan, wait_for_vxlan  # noqa: E402


PORTS = (8080, 8081)


def stop_process(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    proc.terminate()
    proc.wait(timeout=5)


def start_sensor_listeners(stack: ExitStack, hosts: dict) -> None:
    sensor = hosts["sensor"]
    web_dir = Path(stack.enter_context(TemporaryDirectory()))
    (web_dir / "index.html").write_text("Teras Hub sensor service\n", encoding="utf-8")
    for ip in acl.SENSOR_IPS:
        for port in PORTS:
            proc = sensor.popen(
                ["python3", "-m", "http.server", str(port), "--bind", ip, "--directory", str(web_dir)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            stack.callback(stop_process, proc)
    for _ in range(20):
        _, _, code = hosts["door"].pexec(
            "curl", "--noproxy", "*", "--fail", "--silent", "--connect-timeout", "0.3",
            "--max-time", "1.5", "--output", "/dev/null", "http://10.61.20.13:8080/",
        )
        if code == 0:
            return
        time.sleep(0.1)
    raise RuntimeError("Sensor HTTP listeners failed to become ready")


def probe_http(host, address: str, port: int) -> bool:
    url_host = f"[{address}]" if ":" in address else address
    _, _, code = host.pexec(
        "curl", "--noproxy", "*", "--fail", "--silent", "--connect-timeout", "0.25",
        "--max-time", "1.5", "--output", "/dev/null", f"http://{url_host}:{port}/",
    )
    return code == 0


def start_werkzeug_server(stack: ExitStack, port: int, app) -> str:
    server = make_server("127.0.0.1", port, app, threaded=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    stack.callback(server.shutdown)
    return f"http://127.0.0.1:{port}"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("evidence/c6/c6-results.json"))
    parser.add_argument("--audit-log", type=Path, default=Path("evidence/c6/security-audit.jsonl"))
    args = parser.parse_args()

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.audit_log.parent.mkdir(parents=True, exist_ok=True)
    if args.audit_log.exists():
        args.audit_log.unlink()

    ephemeral_tokens = {
        "reader": secrets.token_urlsafe(24),
        "operator": secrets.token_urlsafe(24),
        "remediator": secrets.token_urlsafe(24),
    }

    report: dict = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "before_protection": {},
        "after_protection": {},
        "secret_hygiene": {},
        "passed": False,
    }

    net = Mininet(controller=None, link=TCLink, build=False)
    try:
        with ExitStack() as cleanup:
            cleanup.callback(net.stop)
            cleanup.callback(stop_ospf)

            hv1, hv2, hv3 = build_underlay(net)
            hosts = build_tenant_hosts(net, hv1, hv2)
            net.build()
            net.start()

            configure_underlay(hv1, hv2, hv3)
            configure_ospf(hv1, hv2, hv3)
            configure_vxlan(hv1, hv2, hosts)
            wait_for_vxlan(hosts, timeout=30)
            configure_ipv6(hosts)
            wait_for_ipv6(hosts, timeout=30)

            start_sensor_listeners(cleanup, hosts)
            cleanup.enter_context(acl.attach_sensor_edge(hv2, hosts["sensor"]))
            sensor_pid = hosts["sensor"].pid
            cleanup.enter_context(acl.edge_mode("static", 8080, sensor_pid))

            # ----------------------------------------------------------
            # 1. BEFORE PROTECTION: Unprotected C4 API allows hijacking
            # ----------------------------------------------------------
            insecure_app = create_app(enable_security=False, sensor_pid_provider=lambda: sensor_pid)
            insecure_url = start_werkzeug_server(cleanup, 5001, insecure_app)

            assert probe_http(hosts["door"], "10.61.20.13", 8080), "door:8080 should start allowed"
            hijack = requests.post(f"{insecure_url}/api/v1/acl", json={"backend": "static", "port": 8081}, timeout=5)
            assert hijack.status_code == 200, f"Expected 200 on unprotected API, got {hijack.status_code}"
            door_8080_after_hijack = probe_http(hosts["door"], "10.61.20.13", 8080)
            door_8081_after_hijack = probe_http(hosts["door"], "10.61.20.13", 8081)
            assert not door_8080_after_hijack and door_8081_after_hijack, "Unauthenticated hijack altered live ACL"

            report["before_protection"] = {
                "unauthenticated_post_status": hijack.status_code,
                "door_8080_blocked_by_attacker": not door_8080_after_hijack,
                "door_8081_opened_by_attacker": door_8081_after_hijack,
            }

            # Restore intended baseline port 8080 before testing C6-protected API
            acl.apply("static", 8080, sensor_pid)
            assert probe_http(hosts["door"], "10.61.20.13", 8080)

            # ----------------------------------------------------------
            # 2. AFTER PROTECTION: RBAC + validation + rate-limit + audit
            # ----------------------------------------------------------
            secure_app = create_app(
                enable_security=True,
                sensor_pid_provider=lambda: sensor_pid,
                tokens=ephemeral_tokens,
                audit_log_path=args.audit_log,
                rate_limit_max=15,
                rate_limit_window_sec=10.0,
            )
            secure_url = start_werkzeug_server(cleanup, 5000, secure_app)

            # 2a. Fail-closed token validation test
            fail_closed_rejected = False
            try:
                load_role_tokens({"TERAS_API_READER_TOKEN": "replace-with-random-reader-token"})
            except RuntimeError:
                fail_closed_rejected = True
            assert fail_closed_rejected

            # 2b. Missing token -> 401
            r_missing = requests.post(f"{secure_url}/api/v1/acl", json={"backend": "static", "port": 8081}, timeout=5)
            assert r_missing.status_code == 401
            assert probe_http(hosts["door"], "10.61.20.13", 8080)

            # 2c. Forged token -> 401
            r_forged = requests.post(
                f"{secure_url}/api/v1/acl",
                json={"backend": "static", "port": 8081},
                headers={"Authorization": f"Bearer {secrets.token_urlsafe(24)}"},
                timeout=5,
            )
            assert r_forged.status_code == 401
            assert probe_http(hosts["door"], "10.61.20.13", 8080)

            # 2d. Least-privilege RBAC: reader GET=200, reader POST=403
            r_reader_get = requests.get(
                f"{secure_url}/api/v1/acl?backend=static",
                headers={"Authorization": f"Bearer {ephemeral_tokens['reader']}"},
                timeout=5,
            )
            r_reader_post = requests.post(
                f"{secure_url}/api/v1/acl",
                json={"backend": "static", "port": 8081},
                headers={"Authorization": f"Bearer {ephemeral_tokens['reader']}"},
                timeout=5,
            )
            assert r_reader_get.status_code == 200
            assert r_reader_post.status_code == 403

            # 2e. Strict payload validation -> 400
            op_headers = {"Authorization": f"Bearer {ephemeral_tokens['operator']}"}
            rem_headers = {"Authorization": f"Bearer {ephemeral_tokens['remediator']}"}
            bad_statuses = []
            for bad_payload in (
                {"backend": "static", "port": 99999},
                {"backend": "static; id", "port": 8080},
                {"backend": "static", "port": True},
            ):
                resp = requests.post(f"{secure_url}/api/v1/acl", json=bad_payload, headers=op_headers, timeout=5)
                bad_statuses.append(resp.status_code)
            assert all(code == 400 for code in bad_statuses), f"Expected all 400, got {bad_statuses}"

            # 2f. Authorized operator change -> 200 + live traffic verified; remediator restores 8080 -> 200
            r_op = requests.post(
                f"{secure_url}/api/v1/acl",
                json={"backend": "static", "port": 8081},
                headers=op_headers,
                timeout=5,
            )
            assert r_op.status_code == 200
            assert probe_http(hosts["door"], "10.61.20.13", 8081)
            assert not probe_http(hosts["door"], "10.61.20.13", 8080)
            assert not probe_http(hosts["cctv"], "10.61.20.13", 8081)

            r_rem = requests.post(
                f"{secure_url}/api/v1/acl",
                json={"backend": "static", "port": 8080},
                headers=rem_headers,
                timeout=5,
            )
            assert r_rem.status_code == 200
            assert probe_http(hosts["door"], "10.61.20.13", 8080)
            assert not probe_http(hosts["cctv"], "10.61.20.13", 8080)

            # 2g. Rate limiting burst -> 429 with Retry-After
            burst_codes = []
            retry_after_seen = False
            for _ in range(10):
                b = requests.post(f"{secure_url}/api/v1/acl", json={"backend": "static", "port": 8081}, timeout=5)
                burst_codes.append(b.status_code)
                if b.status_code == 429 and "Retry-After" in b.headers:
                    retry_after_seen = True
            assert 429 in burst_codes and retry_after_seen, f"Rate limiter did not trigger: {burst_codes}"

            # 2h. Metrics and zero-secret audit verification
            metrics_text = requests.get(f"{secure_url}/metrics", timeout=5).text
            assert "teras_api_auth_failures_total" in metrics_text
            assert "teras_api_rate_limited_total" in metrics_text
            assert "teras_api_validation_failures_total" in metrics_text

            audit_text = args.audit_log.read_text(encoding="utf-8")
            leaked_in_audit = any(tok in audit_text for tok in ephemeral_tokens.values())
            assert not leaked_in_audit, "Raw token appeared in audit log!"

            report["after_protection"] = {
                "fail_closed_placeholder_rejected": fail_closed_rejected,
                "missing_token_status": r_missing.status_code,
                "forged_token_status": r_forged.status_code,
                "reader_get_status": r_reader_get.status_code,
                "reader_post_status": r_reader_post.status_code,
                "invalid_payload_statuses": bad_statuses,
                "operator_apply_8081_status": r_op.status_code,
                "remediator_restore_8080_status": r_rem.status_code,
                "rate_limit_429_count": burst_codes.count(429),
                "retry_after_header_present": retry_after_seen,
                "audit_log_raw_token_leaks": 0,
            }

            # ----------------------------------------------------------
            # 3. Secret-leak scanner verification (synthetic + repo)
            # ----------------------------------------------------------
            with TemporaryDirectory() as tmp_dir:
                tmp_path = Path(tmp_dir)
                synthetic_pat = "ghp_" + "Z9yX8wV7uT6sR5qP4oN3mL2kJ1"
                synthetic_key = "-----BEGIN RSA " + "PRIVATE KEY-----\nMIIE...\n"
                (tmp_path / "leaked.py").write_text(f'TOKEN = "{synthetic_pat}"\n', encoding="utf-8")
                (tmp_path / "key.pem").write_text(synthetic_key, encoding="utf-8")
                synthetic_findings = scan_directory(tmp_path)

            repo_findings = scan_directory(REPO_ROOT)
            assert len(synthetic_findings) >= 2, f"Expected synthetic findings, got {synthetic_findings}"
            assert len(repo_findings) == 0, f"Repository scan failed: {repo_findings}"

            report["secret_hygiene"] = {
                "synthetic_leaks_detected": len(synthetic_findings),
                "repo_findings_count": len(repo_findings),
            }

            report["passed"] = True
            args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
            print(json.dumps(report, indent=2))
    finally:
        pass


if __name__ == "__main__":
    main()
