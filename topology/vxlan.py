#!/usr/bin/env python3

from mininet.log import info
import time

TENANTS = {
    "A": {
        "vni": 100,
        "bridge1": "br-a1",
        "bridge2": "br-a2",
    },
    "B": {
        "vni": 200,
        "bridge1": "br-b1",
        "bridge2": "br-b2",
    },
    "C": {
        "vni": 300,
        "bridge1": "br-c1",
        "bridge2": "br-c2",
    },
}

VTEP1 = "10.61.255.1"
VTEP2 = "10.61.255.2"

VXLAN_PORT = 4789


def run_command(node, command):

    output, error, code = node.pexec(
        "bash", "-c", command
    )

    if code != 0:
        raise RuntimeError(
            f"{node.name}: {command}\n"
            f"{output}\n{error}"
        )

    return output


def create_bridge(node, bridge):

    info(f"*** Creating {bridge} on {node.name}\n")

    run_command(
        node,
        f"ip link add {bridge} type bridge"
    )

    run_command(
        node,
        f"ip link set {bridge} mtu 1450"
    )

    run_command(
        node,
        f"ip link set {bridge} up"
    )


def create_vxlan(node, vni, local_ip, remote_ip, bridge):

    vxlan_name = f"vxlan{vni}"

    info(
        f"*** Creating VXLAN {vni} "
        f"on {node.name}\n"
    )

    run_command(
        node,
        f"ip link add {vxlan_name} type vxlan "
        f"id {vni} "
        f"local {local_ip} "
        f"remote {remote_ip} "
        f"dstport {VXLAN_PORT}"
    )

    run_command(
        node,
        f"ip link set {vxlan_name} mtu 1450"
    )

    run_command(
        node,
        f"ip link set {vxlan_name} master {bridge}"
    )

    run_command(
        node,
        f"ip link set {vxlan_name} up"
    )


def attach_interface(node, interface, bridge):

    info(
        f"*** Attaching {interface} "
        f"to {bridge} on {node.name}\n"
    )

    run_command(
        node,
        f"ip addr flush dev {interface}"
    )

    run_command(
        node,
        f"ip link set {interface} mtu 1450"
    )

    run_command(
        node,
        f"ip link set {interface} master {bridge}"
    )

    run_command(
        node,
        f"ip link set {interface} up"
    )


def build_tenant_hosts(net, hv1, hv2):

    info("*** Creating tenant hosts\n")

    # Tenant A
    a1 = net.addHost(
        "a1",
        ip="10.61.10.11/24",
        mac="02:00:00:01:00:11"
    )

    a2 = net.addHost(
        "a2",
        ip="10.61.10.12/24",
        mac="02:00:00:01:00:12"
    )

    # Tenant B
    b1 = net.addHost(
        "b1",
        ip="10.61.10.11/24",
        mac="02:00:00:02:00:11"
    )

    b2 = net.addHost(
        "b2",
        ip="10.61.10.12/24",
        mac="02:00:00:02:00:12"
    )

    # Tenant C
    cctv = net.addHost(
        "cctv",
        ip="10.61.20.11/24",
        mac="02:00:00:03:00:11"
    )

    door = net.addHost(
        "door",
        ip="10.61.20.12/24",
        mac="02:00:00:03:00:12"
    )

    sensor = net.addHost(
        "sensor",
        ip="10.61.20.13/24",
        mac="02:00:00:03:00:13"
    )

    # Tenant A connections
    net.addLink(
        a1,
        hv1,
        intfName1="a1-eth0",
        intfName2="hv1-a"
    )

    net.addLink(
        a2,
        hv2,
        intfName1="a2-eth0",
        intfName2="hv2-a"
    )

    # Tenant B connections
    net.addLink(
        b1,
        hv1,
        intfName1="b1-eth0",
        intfName2="hv1-b"
    )

    net.addLink(
        b2,
        hv2,
        intfName1="b2-eth0",
        intfName2="hv2-b"
    )

    # Tenant C connections
    net.addLink(
        cctv,
        hv1,
        intfName1="cctv-eth0",
        intfName2="hv1-c"
    )

    net.addLink(
        door,
        hv2,
        intfName1="door-eth0",
        intfName2="hv2-c"
    )

    net.addLink(
        sensor,
        hv2,
        intfName1="sensor-eth0",
        intfName2="hv2-sensor"
    )

    return {
        "a1": a1,
        "a2": a2,
        "b1": b1,
        "b2": b2,
        "cctv": cctv,
        "door": door,
        "sensor": sensor,
    }


def configure_vxlan(hv1, hv2, hosts):

    info("*** Configuring tenant overlays\n")

    # Create separate bridges and VXLAN tunnels
    for tenant in TENANTS.values():

        vni = tenant["vni"]

        bridge1 = tenant["bridge1"]
        bridge2 = tenant["bridge2"]

        create_bridge(hv1, bridge1)
        create_bridge(hv2, bridge2)

        create_vxlan(
            hv1,
            vni,
            VTEP1,
            VTEP2,
            bridge1
        )

        create_vxlan(
            hv2,
            vni,
            VTEP2,
            VTEP1,
            bridge2
        )

    # Tenant A
    attach_interface(hv1, "hv1-a", "br-a1")
    attach_interface(hv2, "hv2-a", "br-a2")

    # Tenant B
    attach_interface(hv1, "hv1-b", "br-b1")
    attach_interface(hv2, "hv2-b", "br-b2")

    # Tenant C
    attach_interface(hv1, "hv1-c", "br-c1")
    attach_interface(hv2, "hv2-c", "br-c2")
    attach_interface(
        hv2, "hv2-sensor", "br-c2"
    )

    # Set tenant MTU to accommodate VXLAN overhead
    for name, host in hosts.items():

        run_command(
            host,
            f"ip link set {name}-eth0 mtu 1450"
        )

    info("*** VXLAN configuration completed\n")

def wait_for_vxlan(hosts, timeout=30):

    info("*** Checking VXLAN network readiness\n")

    checks = [
        ("a1", "10.61.10.12"),
        ("b1", "10.61.10.12"),
        ("cctv", "10.61.20.12"),
        ("cctv", "10.61.20.13"),
        ("door", "10.61.20.13"),
    ]

    start = time.monotonic()
    deadline = start + timeout

    while time.monotonic() < deadline:

        all_ready = True

        for source, destination in checks:

            host = hosts[source]

            output, error, code = host.pexec(
                f"ping -c 1 -W 1 {destination}"
            )

            if code != 0:

                all_ready = False
                break

        if all_ready:

            elapsed = time.monotonic() - start

            info(
                f"*** VXLAN network ready "
                f"after {elapsed:.2f} seconds\n"
            )

            return True

        time.sleep(1)

    raise RuntimeError(
        "VXLAN network failed readiness checks "
        f"within {timeout} seconds"
    )