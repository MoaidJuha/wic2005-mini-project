#!/usr/bin/env python3

import os
import time
import subprocess

from pathlib import Path
from mininet.log import info


PROJECT_ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = PROJECT_ROOT / "configs" / "frr"
FRR_BIN = Path("/usr/lib/frr")

PROCESSES = []


def wait_for_socket(process, socket_path, timeout=10):

    deadline = time.monotonic() + timeout

    while time.monotonic() < deadline:

        if process.poll() is not None:
            raise RuntimeError(
                f"FRR daemon exited with code {process.returncode}"
            )

        if socket_path.exists():
            return

        time.sleep(0.2)

    raise RuntimeError(
        f"Timeout waiting for {socket_path}"
    )


def start_daemon(node, daemon, config_file, runtime_dir):

    log_file = runtime_dir / f"{daemon}.log"

    command = [
        str(FRR_BIN / daemon),

        "-N", node.name,

        "-f", str(config_file),

        "-i", str(runtime_dir / f"{daemon}.pid"),

        "-z", str(runtime_dir / "zserv.api"),

        "-A", "127.0.0.1",
    ]

    with open(log_file, "w") as log:

        process = node.popen(
            command,
            stdout=log,
            stderr=subprocess.STDOUT
        )

    PROCESSES.append(process)

    return process


def start_frr(node):

    name = node.name

    info(f"*** Starting FRRouting on {name}\n")

    # Separate runtime directory for each router
    runtime_dir = Path("/var/run/frr") / name

    runtime_dir.mkdir(
        parents=True,
        exist_ok=True
    )

    # Configuration files stored inside the container
    config_dir = Path("/etc/frr") / name

    config_dir.mkdir(
        parents=True,
        exist_ok=True
    )

    # Remove stale sockets and PID files
    for filename in [
        "zserv.api",
        "zebra.vty",
        "ospfd.vty",
        "zebra.pid",
        "ospfd.pid",
    ]:

        path = runtime_dir / filename

        if path.exists():
            path.unlink()

    # Zebra configuration
    zebra_config = config_dir / "zebra.conf"

    zebra_config.write_text(
        f"hostname {name}\n"
    )

    # Copy OSPF configuration from project
    ospf_config = config_dir / "ospfd.conf"

    ospf_config.write_text(
        (CONFIG_DIR / f"{name}.conf").read_text()
    )

    # Set permissions for FRRouting
    subprocess.run(
        [
            "chown",
            "-R",
            "frr:frr",
            str(runtime_dir),
            str(config_dir)
        ],
        check=True
    )

    # Start Zebra
    zebra = start_daemon(
        node,
        "zebra",
        zebra_config,
        runtime_dir
    )

    wait_for_socket(
        zebra,
        runtime_dir / "zserv.api"
    )

    # Start OSPF
    ospfd = start_daemon(
        node,
        "ospfd",
        ospf_config,
        runtime_dir
    )

    wait_for_socket(
        ospfd,
        runtime_dir / "ospfd.vty"
    )

    info(f"*** FRRouting started on {name}\n")

def wait_for_ospf(hv1, hv2, hv3, timeout=60):

    info("*** Checking OSPF network readiness\n")

    checks = [
        (hv1, "10.61.255.1", "10.61.255.2"),
        (hv1, "10.61.255.1", "10.61.255.3"),
        (hv2, "10.61.255.2", "10.61.255.1"),
        (hv2, "10.61.255.2", "10.61.255.3"),
        (hv3, "10.61.255.3", "10.61.255.1"),
        (hv3, "10.61.255.3", "10.61.255.2"),
    ]

    start = time.monotonic()
    deadline = start + timeout

    while time.monotonic() < deadline:

        all_ready = True

        for router, source, destination in checks:

            output, error, code = router.pexec(
                f"ping -I {source} "
                f"-c 1 -W 1 {destination}"
            )

            if code != 0:
                all_ready = False
                break

        primary_route = hv1.cmd(
            "ip route get 10.61.255.2"
        )

        primary_ready = (
            "via 10.61.1.2 " in primary_route
        )

        if all_ready and primary_ready:

            elapsed = time.monotonic() - start

            info(
                f"*** OSPF network ready "
                f"after {elapsed:.2f} seconds\n"
            )

            return True

        time.sleep(1)

    raise RuntimeError(
        "OSPF network failed to converge "
        f"within {timeout} seconds"
    )

def configure_ospf(hv1, hv2, hv3):

    info("*** Starting OSPF routing\n")

    for router in [hv1, hv2, hv3]:

        start_frr(router)

    info("*** Waiting for OSPF convergence\n")

    time.sleep(5)

    info("*** OSPF startup completed\n")


def stop_ospf():

    info("*** Stopping FRRouting processes\n")

    for process in reversed(PROCESSES):

        if process.poll() is None:

            process.terminate()

            try:

                process.wait(timeout=5)

            except subprocess.TimeoutExpired:

                process.kill()
                process.wait()

    PROCESSES.clear()

    info("*** FRRouting stopped\n")