#!/usr/bin/env python3
"""Persistent Teras Hub network runner (C2 + C3 + C5 monitoring services)."""

from __future__ import annotations

import argparse
from contextlib import ExitStack
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
import time

REPO_ROOT = Path(__file__).resolve().parents[1]
ACCESS_CONTROL_DIR = REPO_ROOT / "access-control"
for path in (str(REPO_ROOT), str(ACCESS_CONTROL_DIR)):
    if path not in sys.path:
        sys.path.insert(0, path)

from mininet.link import TCLink
from mininet.log import info, setLogLevel
from mininet.net import Mininet

import acl
from topology.ipv6 import configure_ipv6, wait_for_ipv6
from topology.ospf import configure_ospf, stop_ospf, wait_for_ospf
from topology.underlay import build_underlay, configure_underlay
from topology.vxlan import build_tenant_hosts, configure_vxlan, wait_for_vxlan


PORTS = (8080, 8081)
STATE_PATH = Path(os.environ.get("TERAS_STATE_PATH", "/var/run/teras-hub/state.json"))


def write_state_atomic(payload: dict) -> None:
    """Atomically persist runtime node PIDs and intended policy state."""
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = STATE_PATH.with_suffix(".tmp")
    tmp_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp_path, STATE_PATH)


def clear_state() -> None:
    """Remove live state file during clean shutdown."""
    try:
        if STATE_PATH.exists():
            STATE_PATH.unlink()
    except OSError:
        pass


def stop_process(proc: subprocess.Popen) -> None:
    """Terminate a child process gracefully, killing on timeout."""
    if proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()


def start_sensor_http_servers(stack: ExitStack, sensor) -> None:
    """Start dual-stack test HTTP listeners on ports 8080 and 8081 inside sensor."""
    web_dir = Path(stack.enter_context(TemporaryDirectory(prefix="teras-sensor-")))
    (web_dir / "index.html").write_text("Teras Hub sensor service\n", encoding="utf-8")
    for ip in acl.SENSOR_IPS:
        for port in PORTS:
            proc = sensor.popen(
                ["python3", "-m", "http.server", str(port), "--bind", ip, "--directory", str(web_dir)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            stack.callback(stop_process, proc)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backend", default=os.environ.get("TERAS_ACL_BACKEND", "static"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("TERAS_INTENDED_SENSOR_PORT", "8080")))
    parser.add_argument("--no-monitoring", action="store_true", help="Do not spawn exporter/remediator")
    args = parser.parse_args()

    stop_event = threading.Event()

    def _handle_signal(signum, _frame):
        info(f"\n*** Received signal {signum}, shutting down Teras Hub lab...\n")
        stop_event.set()

    signal.signal(signal.SIGINT, _handle_signal)
    signal.signal(signal.SIGTERM, _handle_signal)

    net = Mininet(controller=None, link=TCLink, build=False)
    child_procs: list[tuple[str, subprocess.Popen]] = []

    try:
        with ExitStack() as cleanup:
            cleanup.callback(clear_state)
            cleanup.callback(net.stop)
            cleanup.callback(stop_ospf)

            hv1, hv2, hv3 = build_underlay(net)
            hosts = build_tenant_hosts(net, hv1, hv2)

            net.build()
            net.start()

            configure_underlay(hv1, hv2, hv3)
            configure_ospf(hv1, hv2, hv3)
            wait_for_ospf(hv1, hv2, hv3, timeout=60)
            configure_vxlan(hv1, hv2, hosts)
            wait_for_vxlan(hosts, timeout=30)
            configure_ipv6(hosts)
            wait_for_ipv6(hosts, timeout=30)

            start_sensor_http_servers(cleanup, hosts["sensor"])
            cleanup.enter_context(acl.attach_sensor_edge(hv2, hosts["sensor"]))
            cleanup.enter_context(acl.edge_mode(args.backend, args.port, hosts["sensor"].pid))

            node_map = {"hv1": hv1.pid, "hv2": hv2.pid, "hv3": hv3.pid}
            for name, host in hosts.items():
                node_map[name] = host.pid

            write_state_atomic(
                {
                    "ready": True,
                    "started_at": datetime.now(timezone.utc).isoformat(),
                    "backend": args.backend,
                    "intended_port": args.port,
                    "nodes": node_map,
                }
            )

            info("*** Teras Hub C2+C3 live lab ready\n")

            if not args.no_monitoring:
                enable_api_shim = os.environ.get(
                    "TERAS_ENABLE_C4_API_SHIM",
                    "false"
                ).lower() in ("1", "true", "yes")
                if enable_api_shim:

                    api_path = (
                        REPO_ROOT / "security" / "c4_api_shim.py"
                    )

                    api_name = "c4-api-shim"

                else:
                    api_path = REPO_ROOT / "api" / "app.py"

                    api_name = "c4-api"

                    # Each newly constructed lab starts from
                    # the configured baseline policy.
                    config_state = Path(
                        os.environ.get(
                            "TERAS_C4_STATE_PATH",
                            "/tmp/teras-hub/state.json"
                        )
                    )

                    config_state.unlink(missing_ok=True)

                if not api_path.exists():
                    raise RuntimeError(
                        f"Management API not found: {api_path}"
                    )

                api_process = subprocess.Popen([
                    sys.executable,
                    str(api_path),
                    "--host", "0.0.0.0",
                    "--port", "5000"
                ])

                child_procs.append((api_name, api_process))


                exporter = subprocess.Popen([sys.executable, str(REPO_ROOT / "monitoring" / "exporter.py")])
                remediator = subprocess.Popen([sys.executable, str(REPO_ROOT / "monitoring" / "remediator.py")])
                child_procs.extend([("exporter", exporter), ("remediator", remediator)])
                for _, proc in child_procs:
                    cleanup.callback(stop_process, proc)

            while not stop_event.is_set():
                for name, proc in child_procs:
                    rc = proc.poll()
                    if rc is not None:
                        raise RuntimeError(f"Monitoring subprocess {name} exited unexpectedly with code {rc}")
                stop_event.wait(timeout=1.0)

    finally:
        clear_state()
        info("*** Teras Hub live lab stopped\n")


if __name__ == "__main__":
    setLogLevel("info")
    main()
