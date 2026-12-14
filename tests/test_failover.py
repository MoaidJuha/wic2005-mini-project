#!/usr/bin/env python3

import time
import csv

from pathlib import Path
from statistics import mean


def measure_failover(net, trials=3):

    hv1 = net.get("hv1")
    a1 = net.get("a1")

    results = []

    evidence_dir = Path("evidence/c2")
    evidence_dir.mkdir(parents=True, exist_ok=True)

    print("\n================================")
    print("C2 FAILOVER PERFORMANCE TEST")
    print("================================")

    for trial in range(1, trials + 1):

        print(f"\n===== TRIAL {trial} =====")

        net.configLinkStatus(
            "hv1", "hv2", "up"
        )

        # Verify the primary path before testing
        deadline = time.monotonic() + 45

        while time.monotonic() < deadline:

            route = hv1.cmd(
                "ip route get 10.61.255.2"
            )

            if "via 10.61.1.2 " in route:
                break

            time.sleep(0.2)

        else:

            raise RuntimeError(
                "Primary route did not converge"
            )

        _, _, code = a1.pexec(
            "ping -c 2 -W 1 10.61.10.12"
        )

        if code != 0:

            raise RuntimeError(
                "Baseline tenant connectivity failed"
            )

        print("Primary route:")
        print(route)

        print("Disabling primary link...")

        start = time.monotonic()

        routing_time = None
        recovery_time = None
        failed_probes = 0

        try:

            net.configLinkStatus(
                "hv1", "hv2", "down"
            )

            deadline = start + 45

            while time.monotonic() < deadline:

                route = hv1.cmd(
                    "ip route get 10.61.255.2"
                )

                if (
                    routing_time is None
                    and "via 10.61.1.6 " in route
                ):

                    routing_time = (
                        time.monotonic() - start
                    )

                _, _, code = a1.pexec(
                    "ping -c 1 -W 0.2 10.61.10.12"
                )

                if code != 0:

                    failed_probes += 1

                elif routing_time is not None:

                    recovery_time = (
                        time.monotonic() - start
                    )

                    break

                time.sleep(0.1)

        finally:

            net.configLinkStatus(
                "hv1", "hv2", "up"
            )

        result = {

            "trial": trial,

            "routing_convergence_seconds":
                round(routing_time, 4)
                if routing_time is not None
                else None,

            "overlay_recovery_seconds":
                round(recovery_time, 4)
                if recovery_time is not None
                else None,

            "failed_probes": failed_probes,

            "status":
                "PASS"
                if recovery_time is not None
                else "FAIL"
        }

        results.append(result)

        print(result)

    output_file = (
        evidence_dir / "failover-results.csv"
    )

    with output_file.open(
        "w",
        newline=""
    ) as file:

        writer = csv.DictWriter(
            file,
            fieldnames=[
                "trial",
                "routing_convergence_seconds",
                "overlay_recovery_seconds",
                "failed_probes",
                "status"
            ]
        )

        writer.writeheader()
        writer.writerows(results)

    successful = [

        result for result in results

        if result["status"] == "PASS"

    ]

    print("\n===== PERFORMANCE SUMMARY =====")

    print(f"Total trials: {len(results)}")
    print(f"Successful trials: {len(successful)}")

    if successful:

        routing_times = [

            result["routing_convergence_seconds"]

            for result in successful

        ]

        recovery_times = [

            result["overlay_recovery_seconds"]

            for result in successful

        ]

        print(
            f"Average routing convergence: "
            f"{mean(routing_times):.4f} seconds"
        )

        print(
            f"Average overlay recovery: "
            f"{mean(recovery_times):.4f} seconds"
        )

        print(
            f"Minimum overlay recovery: "
            f"{min(recovery_times):.4f} seconds"
        )

        print(
            f"Maximum overlay recovery: "
            f"{max(recovery_times):.4f} seconds"
        )

    print(f"\nResults saved to {output_file}")

    return len(successful) == trials