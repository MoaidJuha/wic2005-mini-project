#!/usr/bin/env python3
"""Prometheus exporter for live Teras Hub underlay, VXLAN, OSPF, and C3 ACL telemetry."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import time

from flask import Flask, Response, jsonify
from prometheus_client import CONTENT_TYPE_LATEST, CollectorRegistry, Gauge, generate_latest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from monitoring.common import (
    acl,
    check_sensor_acl_compliance,
    load_state,
    mnexec_run,
    parse_nftables_counters,
    probe_http,
)


SCRAPE_INTERVAL = float(os.environ.get("TERAS_SCRAPE_INTERVAL", "5"))
LISTEN_HOST = os.environ.get("TERAS_EXPORTER_HOST", "0.0.0.0")
LISTEN_PORT = int(os.environ.get("TERAS_EXPORTER_PORT", "9101"))

REGISTRY = CollectorRegistry()

LAB_READY = Gauge("teras_lab_ready", "Whether the Mininet Teras Hub lab is ready (1=ready)", registry=REGISTRY)
IF_UP = Gauge("teras_interface_up", "Interface link status (1=up, 0=down)", ["node", "interface"], registry=REGISTRY)
IF_RX_BYTES = Gauge("teras_interface_rx_bytes", "Interface RX bytes", ["node", "interface"], registry=REGISTRY)
IF_TX_BYTES = Gauge("teras_interface_tx_bytes", "Interface TX bytes", ["node", "interface"], registry=REGISTRY)
IF_RX_PKTS = Gauge("teras_interface_rx_packets", "Interface RX packets", ["node", "interface"], registry=REGISTRY)
IF_TX_PKTS = Gauge("teras_interface_tx_packets", "Interface TX packets", ["node", "interface"], registry=REGISTRY)
IF_RX_DROP = Gauge("teras_interface_rx_dropped", "Interface RX dropped packets", ["node", "interface"], registry=REGISTRY)
IF_TX_DROP = Gauge("teras_interface_tx_dropped", "Interface TX dropped packets", ["node", "interface"], registry=REGISTRY)

OSPF_FULL = Gauge("teras_ospf_neighbors_full", "Number of OSPF Full neighbors per router", ["node"], registry=REGISTRY)

SVC_OK = Gauge(
    "teras_service_probe_success",
    "Building service HTTP probe success (1=ok, 0=fail)",
    ["source", "target", "family", "port"],
    registry=REGISTRY,
)
SVC_LAT = Gauge(
    "teras_service_probe_latency_seconds",
    "Building service TCP/HTTP connect latency in seconds",
    ["source", "target", "family", "port"],
    registry=REGISTRY,
)
SEC_BLOCKED = Gauge(
    "teras_security_probe_blocked",
    "Whether unauthorized client probe to sensor is blocked (1=blocked, 0=exposed)",
    ["source", "target", "family", "port"],
    registry=REGISTRY,
)
TENANT_OK = Gauge(
    "teras_tenant_vxlan_probe_success",
    "Intra-tenant VXLAN ICMP reachability (1=ok, 0=fail)",
    ["tenant"],
    registry=REGISTRY,
)

ACL_PKTS = Gauge("teras_acl_packets", "C3 nftables rule packet counter", ["chain", "action"], registry=REGISTRY)
ACL_BYTES = Gauge("teras_acl_bytes", "C3 nftables rule byte counter", ["chain", "action"], registry=REGISTRY)
ACL_COMPLIANT = Gauge(
    "teras_acl_compliant",
    "Whether sensor ACL matches intended policy and enforces isolation (1=compliant, 0=drift)",
    registry=REGISTRY,
)
SCRAPE_DUR = Gauge(
    "teras_exporter_scrape_duration_seconds",
    "Time spent collecting live telemetry from Mininet namespaces",
    registry=REGISTRY,
)

INTERESTING_IF_RE = re.compile(r"^(hv[123]-eth[01]|vxlan(?:100|200|300))$")


def collect_interfaces(nodes: dict[str, int]) -> None:
    """Collect interface state and counters from hv1, hv2, hv3."""
    for node in ("hv1", "hv2", "hv3"):
        pid = nodes.get(node)
        if not pid:
            continue
        code, out, _ = mnexec_run(pid, "ip", "-j", "-s", "link", "show", timeout=4.0)
        if code != 0:
            continue
        try:
            items = json.loads(out)
        except json.JSONDecodeError:
            continue
        for item in items:
            ifname = item.get("ifname", "")
            if not INTERESTING_IF_RE.match(ifname):
                continue
            flags = item.get("flags", [])
            is_up = 1 if ("UP" in flags and item.get("operstate") != "DOWN") else 0
            stats = item.get("stats64", {})
            rx = stats.get("rx", {})
            tx = stats.get("tx", {})
            IF_UP.labels(node=node, interface=ifname).set(is_up)
            IF_RX_BYTES.labels(node=node, interface=ifname).set(rx.get("bytes", 0))
            IF_TX_BYTES.labels(node=node, interface=ifname).set(tx.get("bytes", 0))
            IF_RX_PKTS.labels(node=node, interface=ifname).set(rx.get("packets", 0))
            IF_TX_PKTS.labels(node=node, interface=ifname).set(tx.get("packets", 0))
            IF_RX_DROP.labels(node=node, interface=ifname).set(rx.get("dropped", 0))
            IF_TX_DROP.labels(node=node, interface=ifname).set(tx.get("dropped", 0))


def collect_ospf() -> None:
    """Collect OSPF Full neighbor counts via FRR vtysh per router daemon."""
    for node in ("hv1", "hv2", "hv3"):
        full_count = 0
        try:
            proc = subprocess.run(
                ["vtysh", "-N", node, "-c", "show ip ospf neighbor json"],
                capture_output=True,
                text=True,
                timeout=4.0,
            )
            if proc.returncode == 0 and proc.stdout.strip().startswith("{"):
                data = json.loads(proc.stdout)
                neighbors = data.get("neighbors", {})
                for entries in neighbors.values():
                    if isinstance(entries, list):
                        for entry in entries:
                            if str(entry.get("nbrState", "")).startswith("Full"):
                                full_count += 1
        except (subprocess.SubprocessError, json.JSONDecodeError, OSError):
            full_count = 0
        OSPF_FULL.labels(node=node).set(full_count)


def collect_probes(state: dict) -> None:
    """Run lightweight building service, security boundary, and tenant VXLAN probes."""
    nodes = state.get("nodes", {})
    intended_port = int(state.get("intended_port", 8080))
    port_str = str(intended_port)

    door_pid = nodes.get("door")
    if door_pid:
        for family, addr in zip(("ipv4", "ipv6"), acl.SENSOR_IPS):
            ok, latency, _ = probe_http(int(door_pid), addr, intended_port)
            SVC_OK.labels(source="door", target="sensor", family=family, port=port_str).set(1 if ok else 0)
            if latency is not None:
                SVC_LAT.labels(source="door", target="sensor", family=family, port=port_str).set(latency)

    cctv_pid = nodes.get("cctv")
    if cctv_pid:
        ok, _, _ = probe_http(int(cctv_pid), acl.SENSOR_IPS[0], intended_port)
        SEC_BLOCKED.labels(source="cctv", target="sensor", family="ipv4", port=port_str).set(0 if ok else 1)

    tenant_checks = (
        ("startup", "a1", "10.61.10.12"),
        ("research", "b1", "10.61.10.12"),
        ("building", "cctv", "10.61.20.12"),
    )
    for tenant, host_name, dst_ip in tenant_checks:
        pid = nodes.get(host_name)
        if not pid:
            continue
        code, _, _ = mnexec_run(int(pid), "ping", "-c", "1", "-W", "1", dst_ip, timeout=3.0)
        TENANT_OK.labels(tenant=tenant).set(1 if code == 0 else 0)


def collect_acl_state(state: dict) -> None:
    """Collect C3 nftables counters and overall ACL compliance status."""
    compliant, _, nft_text = check_sensor_acl_compliance(state, verify_traffic=True)
    ACL_COMPLIANT.set(1 if compliant else 0)

    counters = parse_nftables_counters(nft_text)
    expected_keys = [
        ("to_sensor", "accept_nd"),
        ("to_sensor", "accept_ipv4"),
        ("to_sensor", "accept_ipv6"),
        ("to_sensor", "drop"),
        ("from_sensor", "accept_nd"),
        ("from_sensor", "accept_ipv4"),
        ("from_sensor", "accept_ipv6"),
        ("from_sensor", "drop"),
    ]
    for chain, action in expected_keys:
        pkts, byte_count = counters.get((chain, action), (0, 0))
        ACL_PKTS.labels(chain=chain, action=action).set(pkts)
        ACL_BYTES.labels(chain=chain, action=action).set(byte_count)


def collect_once() -> None:
    """Run one full telemetry collection pass."""
    started = time.monotonic()
    state = load_state()
    if not state:
        LAB_READY.set(0)
        ACL_COMPLIANT.set(0)
        SCRAPE_DUR.set(round(time.monotonic() - started, 4))
        return

    LAB_READY.set(1)
    nodes = state.get("nodes", {})
    collect_interfaces(nodes)
    collect_ospf()
    collect_probes(state)
    collect_acl_state(state)
    SCRAPE_DUR.set(round(time.monotonic() - started, 4))


def collector_loop(stop_event: threading.Event) -> None:
    """Background loop updating gauges every SCRAPE_INTERVAL seconds."""
    while not stop_event.is_set():
        try:
            collect_once()
        except Exception as exc:  # noqa: BLE001
            print(f"[exporter] collection error: {exc}", file=sys.stderr, flush=True)
        stop_event.wait(timeout=SCRAPE_INTERVAL)


app = Flask(__name__)


@app.get("/health")
def health():
    state = load_state()
    return jsonify({"status": "ok", "lab_ready": bool(state)}), 200


@app.get("/metrics")
def metrics():
    return Response(generate_latest(REGISTRY), mimetype=CONTENT_TYPE_LATEST)


def main() -> None:
    collect_once()
    stop_event = threading.Event()
    worker = threading.Thread(target=collector_loop, args=(stop_event,), daemon=True)
    worker.start()
    try:
        app.run(host=LISTEN_HOST, port=LISTEN_PORT, threaded=True, use_reloader=False)
    finally:
        stop_event.set()


if __name__ == "__main__":
    main()
