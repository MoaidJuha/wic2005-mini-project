#!/usr/bin/env python3
"""Manage the two-port sensor ACL edge in the isolated Teras Hub lab."""

import argparse
from contextlib import ExitStack, contextmanager
import os
import subprocess


BRIDGE = "c3-sensor"
TABLE = "teras_c3"
UPLINK = "c3-up"
SENSOR = "hv2-sensor"
OVERLAY_BRIDGE = "br-c2"
PEER = "c3-peer"
CLIENT_IPS = ("10.61.20.12", "fd00:1761:20::12")
SENSOR_IPS = ("10.61.20.13", "fd00:1761:20::13")
SENSOR_INTERFACE = "sensor-eth0"


def run(*args, input=None):
    return subprocess.run(
        args, input=input, text=True, check=True, capture_output=True, timeout=15
    ).stdout


def node_run(node, *args):
    out, error, code = node.pexec(*args)
    if code:
        raise RuntimeError(f"{node.name}: {args}: {out}{error}")
    return out


@contextmanager
def attach_sensor_edge(hv2, sensor):
    """Insert the two-port edge at the C2 sensor link and restore it on exit."""
    with ExitStack() as restore:
        node_run(hv2, "ip", "link", "set", SENSOR, "down")
        restore.callback(node_run, hv2, "ip", "link", "set", SENSOR, "up")
        node_run(hv2, "ip", "link", "set", SENSOR, "nomaster")
        restore.callback(node_run, hv2, "ip", "link", "set", SENSOR, "master", OVERLAY_BRIDGE)
        node_run(hv2, "ip", "link", "set", SENSOR, "netns", str(os.getpid()))
        restore.callback(run, "ip", "link", "set", SENSOR, "netns", str(hv2.pid))
        run("ip", "link", "add", UPLINK, "mtu", "1450", "type", "veth",
            "peer", "name", PEER, "mtu", "1450")
        restore.callback(run, "ip", "link", "delete", UPLINK)
        run("ip", "link", "set", PEER, "netns", str(hv2.pid))
        node_run(hv2, "ip", "link", "set", PEER, "master", OVERLAY_BRIDGE)
        # software OVS reads frames from veth peers without checksum offload metadata
        node_run(hv2, "ethtool", "-K", PEER, "tx", "off")
        features = node_run(sensor, "ethtool", "-k", SENSOR_INTERFACE)
        if "tx-checksumming: on" in features:
            node_run(sensor, "ethtool", "-K", SENSOR_INTERFACE, "tx", "off")
            restore.callback(node_run, sensor, "ethtool", "-K", SENSOR_INTERFACE, "tx", "on")
        node_run(hv2, "ip", "link", "set", PEER, "up")
        yield


@contextmanager
def edge_mode(backend, port, sensor_pid):
    """Start one ACL switch with policy installed before its links come up."""
    with ExitStack() as cleanup:
        if backend == "static":
            run("ip", "link", "add", BRIDGE, "type", "bridge", "mcast_snooping", "0")
            cleanup.callback(run, "ip", "link", "delete", BRIDGE)
            for interface in (UPLINK, SENSOR):
                run("ip", "link", "set", interface, "master", BRIDGE)
        elif backend == "openflow":
            run("ovs-vsctl", "add-br", BRIDGE, "--", "set", "Bridge", BRIDGE,
                "datapath_type=netdev", "fail_mode=secure", "protocols=OpenFlow14")
            cleanup.callback(run, "ovs-vsctl", "del-br", BRIDGE)
            for interface in (UPLINK, SENSOR):
                run("ovs-vsctl", "add-port", BRIDGE, interface)
        else:
            raise ValueError(f"Unknown ACL backend: {backend}")
        apply(backend, port, sensor_pid)
        if backend == "static":
            cleanup.callback(sensor_nft, sensor_pid, "delete", "table", "inet", TABLE)
        run("ip", "link", "set", BRIDGE, "up")
        for interface in (UPLINK, SENSOR):
            run("ip", "link", "set", interface, "up")
            cleanup.callback(run, "ip", "link", "set", interface, "down")
        yield


def sensor_nft(sensor_pid, *args, input=None):
    if type(sensor_pid) is not int or sensor_pid < 1:
        raise ValueError("Static ACL requires the running Mininet sensor PID")
    return run("mnexec", "-a", str(sensor_pid), "nft", *args, input=input)


def static_policy(port, sensor_pid):
    """Rebuild only our table in a single nftables transaction."""
    tables = sensor_nft(sensor_pid, "list", "tables").splitlines()
    replace = f"delete table inet {TABLE}\n" if f"table inet {TABLE}" in tables else ""
    rules = []
    for chain, sources, destinations, side in (
        ("to_sensor", CLIENT_IPS, SENSOR_IPS, "dport"),
        ("from_sensor", SENSOR_IPS, CLIENT_IPS, "sport"),
    ):
        rules.append(f"""
        chain {chain} {{
            icmpv6 type {{ nd-neighbor-solicit, nd-neighbor-advert }} counter accept
            ip saddr {sources[0]} ip daddr {destinations[0]} tcp {side} {port} counter accept
            ip6 saddr {sources[1]} ip6 daddr {destinations[1]} tcp {side} {port} counter accept
            counter drop
        }}
        """)
    return replace + f"""
    table inet {TABLE} {{
        {''.join(rules)}
        chain input {{
            type filter hook input priority 0; policy accept;
            iifname "{SENSOR_INTERFACE}" jump to_sensor
        }}
        chain output {{
            type filter hook output priority 0; policy accept;
            oifname "{SENSOR_INTERFACE}" jump from_sensor
        }}
    }}
    """


def ofport(interface):
    number = int(run("ovs-vsctl", "get", "Interface", interface, "ofport"))
    if number <= 0:
        raise RuntimeError(f"No OpenFlow port for {interface}")
    return number


def openflow_policy(port):
    uplink, sensor = ofport(UPLINK), ofport(SENSOR)
    flows = ["priority=0,actions=drop"]
    for ingress, egress, sources, destinations, side in (
        (uplink, sensor, CLIENT_IPS, SENSOR_IPS, "tcp_dst"),
        (sensor, uplink, SENSOR_IPS, CLIENT_IPS, "tcp_src"),
    ):
        output = f"actions=output:{egress}"
        flows.append(f"priority=200,in_port={ingress},arp,{output}")
        for kind in (135, 136):
            flows.append(
                f"priority=200,in_port={ingress},icmp6,icmpv6_type={kind},{output}"
            )
        match = f"priority=200,in_port={ingress}"
        flows.extend((
            f"{match},tcp,nw_src={sources[0]},nw_dst={destinations[0]},{side}={port},{output}",
            f"{match},tcp6,ipv6_src={sources[1]},ipv6_dst={destinations[1]},{side}={port},{output}",
        ))
    return "\n".join(flows) + "\n"


def apply(backend, port, sensor_pid=None):
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError("TCP port must be an integer from 1 to 65535")
    if backend == "static":
        sensor_nft(sensor_pid, "-f", "-", input=static_policy(port, sensor_pid))
    elif backend == "openflow":
        run("ovs-ofctl", "-O", "OpenFlow14", "--bundle", "replace-flows", BRIDGE, "-",
            input=openflow_policy(port))
    else:
        raise ValueError(f"Unknown ACL backend: {backend}")


def read(backend, sensor_pid=None):
    if backend == "static":
        return sensor_nft(sensor_pid, "list", "table", "inet", TABLE)
    if backend == "openflow":
        return run("ovs-ofctl", "-O", "OpenFlow14", "dump-flows", BRIDGE)
    raise ValueError(f"Unknown ACL backend: {backend}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("apply", "read"))
    parser.add_argument("backend", choices=("static", "openflow"))
    parser.add_argument("--port", type=int)
    parser.add_argument("--sensor-pid", type=int)
    args = parser.parse_args()
    if args.backend == "static" and not args.sensor_pid:
        parser.error("--sensor-pid is required for static mode")
    if args.action == "apply":
        if args.port is None:
            parser.error("--port is required for apply")
        apply(args.backend, args.port, args.sensor_pid)
    else:
        print(read(args.backend, args.sensor_pid), end="")


if __name__ == "__main__":
    main()
