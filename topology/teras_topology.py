#!/usr/bin/env python3

import argparse

from mininet.net import Mininet
from mininet.link import TCLink
from mininet.cli import CLI
from mininet.log import setLogLevel, info

from topology.underlay import (
    build_underlay,
    configure_underlay
)

from topology.ospf import (
    configure_ospf,
    stop_ospf
)

from topology.vxlan import (
    build_tenant_hosts,
    configure_vxlan,
    wait_for_vxlan
)

from topology.ipv6 import (
    configure_ipv6,
    wait_for_ipv6
)

from tests.test_c2 import C2Tests
from tests.test_failover import measure_failover
from tests.test_ipv6 import IPv6Tests


def main():

    # ==========================================
    # Command-line arguments
    # ==========================================

    parser = argparse.ArgumentParser(
        description="Teras Hub Network"
    )

    mode = parser.add_mutually_exclusive_group()

    mode.add_argument(
        "--test",
        action="store_true",
        help="Run automated C2 tests"
    )

    mode.add_argument(
        "--failover-test",
        action="store_true",
        help="Measure failover performance"
    )

    mode.add_argument(
    "--ipv6-test",
    action="store_true",
    help="Run automated IPv6 tests"
)

    parser.add_argument(
        "--trials",
        type=int,
        default=3,
        help="Number of failover trials"
    )

    args = parser.parse_args()

    if args.trials < 1:
        parser.error("--trials must be at least 1")

    # ==========================================
    # Initialize Mininet
    # ==========================================

    net = Mininet(
        controller=None,
        link=TCLink,
        build=False
    )

    try:

        # Phase 1: Build underlay
        hv1, hv2, hv3 = build_underlay(net)

        # Phase 2: Create tenant hosts
        hosts = build_tenant_hosts(
            net,
            hv1,
            hv2
        )

        # Start Mininet
        net.build()
        net.start()

        # Phase 3: Configure underlay
        configure_underlay(
            hv1,
            hv2,
            hv3
        )

        # Phase 4: Configure OSPF
        configure_ospf(
            hv1,
            hv2,
            hv3
        )

        # Phase 5: Configure VXLAN
        configure_vxlan(
            hv1,
            hv2,
            hosts
        )

        # Verify the overlay before starting tests
        wait_for_vxlan(
        hosts,
        timeout=30
        )

        # Configure IPv6 tenant addresses
        configure_ipv6(hosts)

        wait_for_ipv6(
            hosts,
            timeout=30
        )

        # Display network information
        info("\n")
        info("======================================\n")
        info("         TERAS HUB NETWORK            \n")
        info("======================================\n")
        info("Underlay : Triangular topology\n")
        info("Routing  : OSPF Area 0\n")
        info("Primary  : hv1 -> hv2\n")
        info("Backup   : hv1 -> hv3 -> hv2\n")
        info("--------------------------------------\n")
        info("Tenant A : VNI 100\n")
        info("Tenant B : VNI 200\n")
        info("Tenant C : VNI 300\n")
        info("======================================\n")
        info("\n")

        # ======================================
        # Execution mode
        # ======================================

        if args.test:

            tester = C2Tests(net)

            if not tester.run():
                raise SystemExit(1)

        elif args.failover_test:

            if not measure_failover(
                net,
                trials=args.trials
            ):
                raise SystemExit(1)

        elif args.ipv6_test:

            tester = IPv6Tests(net)

            if not tester.run():
             raise SystemExit(1)

        else:

            CLI(net)

    finally:

        # Stop routing processes
        stop_ospf()

        # Clean up Mininet
        net.stop()


if __name__ == "__main__":

    setLogLevel("info")

    main()