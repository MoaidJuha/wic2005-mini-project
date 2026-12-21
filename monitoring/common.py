#!/usr/bin/env python3
"""Shared helpers for Teras Hub C5 telemetry and closed-loop remediation."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess
import sys
from typing import Any


REPO_ROOT = Path(__file__).resolve().parents[1]
ACCESS_CONTROL_DIR = REPO_ROOT / "access-control"
if str(ACCESS_CONTROL_DIR) not in sys.path:
    sys.path.insert(0, str(ACCESS_CONTROL_DIR))

import acl  # noqa: E402


STATE_PATH = Path(os.environ.get("TERAS_STATE_PATH", "/var/run/teras-hub/state.json"))
C4_STATE_PATH = Path(
    os.environ.get(
        "TERAS_C4_STATE_PATH",
        "/tmp/teras-hub/state.json"
    )
)
AUDIT_LOG_PATH = Path(
    os.environ.get("TERAS_REMEDIATION_AUDIT_LOG", "/var/log/teras-hub/remediation-audit.jsonl")
)


def load_state(path: Path = STATE_PATH):

    if not path.exists():
        return None

    try:

        data = json.loads(
            path.read_text(encoding="utf-8")
        )

        if not isinstance(data, dict):
            return None

        if not data.get("ready"):
            return None

        use_shim = os.environ.get(
            "TERAS_ENABLE_C4_API_SHIM",
            "false"
        ).lower() in ("1", "true", "yes")

        # Read the approved policy from C4
        # when the real API is enabled.
        if not use_shim and C4_STATE_PATH.exists():

            config = json.loads(
                C4_STATE_PATH.read_text(
                    encoding="utf-8"
                )
            )

            approved_acl = config.get("acl", {})

            if approved_acl:

                data["backend"] = approved_acl[
                    "backend"
                ]

                data["intended_port"] = approved_acl[
                    "port"
                ]

                data["config_version"] = config.get(
                    "version", 0
                )

        return data

    except (
        OSError,
        json.JSONDecodeError,
        KeyError,
        TypeError
    ):

        return None


def mnexec_run(pid: int, *args: str, timeout: float = 5.0) -> tuple[int, str, str]:
    """Run a command inside a Mininet node network namespace via mnexec."""
    proc = subprocess.run(
        ["mnexec", "-a", str(pid), *args],
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    return proc.returncode, proc.stdout, proc.stderr


def probe_http(pid: int, address: str, port: int, timeout_sec: float = 1.5) -> tuple[bool, float | None, int]:
    """Probe an HTTP endpoint from inside a Mininet node namespace using curl."""
    url_host = f"[{address}]" if ":" in address else address
    code, out, _ = mnexec_run(
        pid,
        "curl",
        "--noproxy",
        "*",
        "--fail",
        "--silent",
        "--show-error",
        "--connect-timeout",
        "0.3",
        "--max-time",
        str(timeout_sec),
        "--output",
        "/dev/null",
        "--write-out",
        "%{time_connect}",
        f"http://{url_host}:{port}/",
        timeout=timeout_sec + 1.5,
    )
    if code == 0:
        try:
            return True, float(out.strip()), code
        except ValueError:
            return True, None, code
    return False, None, code


def parse_nftables_counters(nft_text: str) -> dict[tuple[str, str], tuple[int, int]]:
    """Parse packets and bytes per (chain, action) from `nft list table inet teras_c3`."""
    counters: dict[tuple[str, str], tuple[int, int]] = {}
    current_chain: str | None = None
    counter_re = re.compile(r"counter packets (\d+) bytes (\d+)\s+(accept|drop)\b")

    for raw_line in nft_text.splitlines():
        line = raw_line.strip()
        if line.startswith("chain "):
            current_chain = line.split()[1]
            continue
        if line == "}":
            current_chain = None
            continue
        if current_chain not in ("to_sensor", "from_sensor"):
            continue
        match = counter_re.search(line)
        if not match:
            continue
        packets = int(match.group(1))
        byte_count = int(match.group(2))
        verdict = match.group(3)
        if verdict == "drop":
            action = "drop"
        elif "icmpv6" in line:
            action = "accept_nd"
        elif "ip6 " in line:
            action = "accept_ipv6"
        elif "ip " in line:
            action = "accept_ipv4"
        else:
            action = "accept_other"
        counters[(current_chain, action)] = (packets, byte_count)
    return counters


def check_nftables_structure(nft_text: str, intended_port: int) -> tuple[bool, str]:
    """Verify that inet teras_c3 matches the expected C3 static policy structure."""
    if f"table inet {acl.TABLE}" not in nft_text:
        return False, f"missing table inet {acl.TABLE}"

    required_snippets = [
        f'iifname "{acl.SENSOR_INTERFACE}" jump to_sensor',
        f'oifname "{acl.SENSOR_INTERFACE}" jump from_sensor',
        f"ip saddr {acl.CLIENT_IPS[0]} ip daddr {acl.SENSOR_IPS[0]} tcp dport {intended_port} ",
        f"ip6 saddr {acl.CLIENT_IPS[1]} ip6 daddr {acl.SENSOR_IPS[1]} tcp dport {intended_port} ",
        f"ip saddr {acl.SENSOR_IPS[0]} ip daddr {acl.CLIENT_IPS[0]} tcp sport {intended_port} ",
        f"ip6 saddr {acl.SENSOR_IPS[1]} ip6 daddr {acl.CLIENT_IPS[1]} tcp sport {intended_port} ",
    ]
    for snippet in required_snippets:
        if snippet not in nft_text:
            return False, f"missing rule snippet: {snippet.strip()}"

    counters = parse_nftables_counters(nft_text)
    if ("to_sensor", "drop") not in counters or ("from_sensor", "drop") not in counters:
        return False, "missing trailing drop rule in to_sensor/from_sensor"
    return True, "ok"


def check_sensor_acl_compliance(
    state: dict[str, Any],
    verify_traffic: bool = True,
) -> tuple[bool, str, str]:
    """Check whether the live sensor ACL matches intended policy and enforces isolation."""
    nodes = state.get("nodes", {})
    sensor_pid = nodes.get("sensor")
    door_pid = nodes.get("door")
    cctv_pid = nodes.get("cctv")
    intended_port = int(state.get("intended_port", 8080))
    backend = state.get("backend", "static")

    if not sensor_pid:
        return False, "missing sensor pid in lab state", ""

    if backend != "static":
        return False, f"unsupported backend for compliance check: {backend}", ""

    try:
        nft_text = acl.read("static", int(sensor_pid))
    except (subprocess.SubprocessError, OSError, ValueError) as exc:
        return False, f"nftables read failed: {exc}", ""

    ok_struct, reason = check_nftables_structure(nft_text, intended_port)
    if not ok_struct:
        return False, reason, nft_text

    if verify_traffic:
        if not door_pid or not cctv_pid:
            return False, "missing door/cctv pid in lab state", nft_text
        for addr in acl.SENSOR_IPS:
            allowed_ok, _, allowed_code = probe_http(int(door_pid), addr, intended_port)
            if not allowed_ok:
                return False, f"door probe to {addr}:{intended_port} failed (curl={allowed_code})", nft_text
        cctv_ok, _, _ = probe_http(int(cctv_pid), acl.SENSOR_IPS[0], intended_port)
        if cctv_ok:
            return False, f"cctv unexpectedly reached sensor on {intended_port}", nft_text

    return True, "compliant", nft_text
