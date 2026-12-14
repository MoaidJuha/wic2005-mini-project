#!/usr/bin/env python3
"""Compare both ACL engines on the same running C2 Mininet topology."""

import argparse
from contextlib import ExitStack
from datetime import datetime
import json
import os
from pathlib import Path
import platform
import re
import statistics
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter, sleep

sys.path.insert(0, str(Path.cwd()))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "access-control"))

from mininet.link import TCLink
from mininet.net import Mininet
from topology.ipv6 import configure_ipv6, wait_for_ipv6
from topology.ospf import configure_ospf, stop_ospf
from topology.underlay import build_underlay, configure_underlay
from topology.vxlan import build_tenant_hosts, configure_vxlan, wait_for_vxlan

import acl


PORTS = (8080, 8081)


def stop_server(process):
    process.terminate()
    process.wait(timeout=5)


def probe(host, address, port, allow):
    url_host = f"[{address}]" if ":" in address else address
    out, error, code = host.pexec(
        "curl", "--noproxy", "*", "--fail", "--silent", "--show-error",
        "--connect-timeout", "0.25", "--max-time", "2", "--output", "/dev/null",
        "--write-out", "%{time_connect}", f"http://{url_host}:{port}/"
    )
    if allow and code == 0:
        return round(float(out) * 1000, 3), code
    if not allow and code in (7, 28):
        return None, code
    raise RuntimeError(f"{host.name} → {address}:{port}: allow={allow}, curl={code}: {error}")


def start_listeners(stack, hosts):
    sensor = hosts["sensor"]
    directory = Path(stack.enter_context(TemporaryDirectory()))
    (directory / "index.html").write_text("Teras Hub sensor test service\n", encoding="utf-8")
    for ip in acl.SENSOR_IPS:
        for port in PORTS:
            process = sensor.popen(
                ["python3", "-m", "http.server", str(port), "--bind", ip, "--directory", str(directory)],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            stack.callback(stop_server, process)
    # Positive controls: both ports listen before any ACL is attached.
    for address in acl.SENSOR_IPS:
        for port in PORTS:
            for attempt in range(20):
                try:
                    probe(hosts["door"], address, port, True)
                    probe(hosts["cctv"], address, port, True)
                    break
                except RuntimeError:
                    if attempt == 19:
                        raise
                    sleep(0.1)


def measurements(mode, hosts, samples):
    policy_checks = []
    latencies = {"IPv4": [], "IPv6": []}
    updates = []
    sensor_pid = hosts["sensor"].pid
    with acl.edge_mode(mode, PORTS[0], sensor_pid):
        for family, address in zip(latencies, acl.SENSOR_IPS):
            try:
                for _ in range(5):
                    probe(hosts["door"], address, PORTS[0], True)
            except RuntimeError:
                print(acl.read(mode, sensor_pid), file=sys.stderr)
                if mode == "openflow":
                    print(acl.run("ovs-ofctl", "-O", "OpenFlow14", "dump-ports", acl.BRIDGE),
                          file=sys.stderr)
                    cap = hosts["sensor"].popen(
                        ["timeout", "2", "tcpdump", "-i", "sensor-eth0", "-nn", "-l", "-vv",
                         "tcp", "port", str(PORTS[0])], stdout=subprocess.PIPE,
                        stderr=subprocess.STDOUT, text=True)
                    sleep(0.2)
                    try:
                        probe(hosts["door"], address, PORTS[0], True)
                    except RuntimeError:
                        pass
                    print(cap.communicate(timeout=3)[0], file=sys.stderr)
                raise
            for source, port, allowed, boundary in (
                ("door", PORTS[0], True, "ACL"),
                ("door", PORTS[1], False, "ACL"),
                ("cctv", PORTS[0], False, "ACL"),
                ("a1", PORTS[0], False, "VXLAN"),
                ("b1", PORTS[0], False, "VXLAN"),
            ):
                _, result = probe(hosts[source], address, port, allowed)
                policy_checks.append({"family": family, "source": source, "port": port,
                                      "boundary": boundary, "allowed": allowed, "curl_exit": result})
            for _ in range(samples):
                latency, _ = probe(hosts["door"], address, PORTS[0], True)
                latencies[family].append(latency)

        for index in range(samples):
            new = PORTS[(index + 1) % len(PORTS)]
            previous = PORTS[index % len(PORTS)]
            started = perf_counter()
            acl.apply(mode, new, sensor_pid)
            observed = acl.read(mode, sensor_pid)
            selector = f"tcp dport {new}" if mode == "static" else rf"(?:tp_dst|tcp_dst)={new}\b"
            if len(re.findall(selector, observed)) != 2:
                raise RuntimeError(f"TCP port {new} missing on readback:\n{observed}")
            for address in acl.SENSOR_IPS:
                probe(hosts["door"], address, new, True)
            updates.append(round((perf_counter() - started) * 1000, 3))
            for address in acl.SENSOR_IPS:
                probe(hosts["door"], address, previous, False)
        return {"mode": mode, "policy_checks": policy_checks, "connect_ms": latencies,
                "update_and_probe_ms": updates, "rules_and_counters": acl.read(mode, sensor_pid)}


def summary(runs, mode):
    results = [data for data in runs if data["mode"] == mode]
    output = {"policy_checks": sum(len(data["policy_checks"]) for data in results)}
    metrics = {family: [value for data in results for value in data["connect_ms"][family]]
               for family in ("IPv4", "IPv6")}
    metrics["update"] = [value for data in results for value in data["update_and_probe_ms"]]
    for name, values in metrics.items():
        output[f"{name}_ms"] = {"n": len(values), "median": statistics.median(values),
                                "p95": sorted(values)[(95 * len(values) + 99) // 100 - 1]}
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--samples", type=int, default=12, help="samples per mode per round")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.samples < 1:
        parser.error("--samples must be positive")
    report = {
        "time": datetime.now().astimezone().isoformat(), "kernel": platform.release(),
        "c2_revision": os.environ.get("TERAS_C2_REVISION", "unspecified"),
        "nftables": acl.run("nft", "--version").strip(),
        "ovs": acl.run("ovs-vsctl", "--version").splitlines()[0],
        "samples_per_round": args.samples,
        "round_order": ("static", "openflow", "openflow", "static"),
        "runs": [],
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
            wait_for_vxlan(hosts)
            configure_ipv6(hosts)
            wait_for_ipv6(hosts)
            start_listeners(cleanup, hosts)
            report["dual_stack_http_listeners_verified_before_acl"] = list(PORTS)
            cleanup.enter_context(acl.attach_sensor_edge(hv2, hosts["sensor"]))
            for mode in report["round_order"]:
                print(f"C3: measuring {mode}", flush=True)
                report["runs"].append(measurements(mode, hosts, args.samples))
            report["summary"] = {mode: summary(report["runs"], mode)
                                 for mode in ("static", "openflow")}
    except (RuntimeError, OSError, subprocess.SubprocessError) as error:
        report["error"] = str(error)
        if isinstance(error, subprocess.CalledProcessError):
            report["stderr"] = error.stderr
        raise
    finally:
        args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report["summary"], indent=2))


if __name__ == "__main__":
    main()
