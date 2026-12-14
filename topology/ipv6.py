#!/usr/bin/env python3

from mininet.log import info
import time


IPV6_ADDRESSES = {
    "a1": "fd00:1761:10::11/64",
    "a2": "fd00:1761:10::12/64",

    "b1": "fd00:1761:10::11/64",
    "b2": "fd00:1761:10::12/64",

    "cctv": "fd00:1761:20::11/64",
    "door": "fd00:1761:20::12/64",
    "sensor": "fd00:1761:20::13/64"
}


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


def configure_ipv6(hosts):

    info("*** Configuring tenant IPv6 addresses\n")

    for name, address in IPV6_ADDRESSES.items():

        host = hosts[name]
        interface = f"{name}-eth0"

        # Enable IPv6
        run_command(
            host,
            "sysctl -w net.ipv6.conf.all.disable_ipv6=0"
        )

        run_command(
            host,
            f"sysctl -w "
            f"net.ipv6.conf.{interface}.disable_ipv6=0"
        )

        # Assign IPv6 address
        run_command(
            host,
            f"ip -6 addr replace {address} dev {interface}"
        )

        info(
            f"*** {name}: {address}\n"
        )

    info("*** IPv6 configuration completed\n")


def wait_for_ipv6(hosts, timeout=30):

    info("*** Checking IPv6 network readiness\n")

    checks = [
        ("a1", "fd00:1761:10::12"),
        ("b1", "fd00:1761:10::12"),
        ("cctv", "fd00:1761:20::12"),
        ("cctv", "fd00:1761:20::13"),
        ("door", "fd00:1761:20::13"),
    ]

    start = time.monotonic()
    deadline = start + timeout

    while time.monotonic() < deadline:

        all_ready = True

        for source, destination in checks:

            _, _, code = hosts[source].pexec(
                f"ping -6 -c 1 -W 1 {destination}"
            )

            if code != 0:
                all_ready = False
                break

        if all_ready:

            elapsed = time.monotonic() - start

            info(
                f"*** IPv6 network ready "
                f"after {elapsed:.2f} seconds\n"
            )

            return True

        time.sleep(1)

    raise RuntimeError(
        "IPv6 readiness checks failed"
    )