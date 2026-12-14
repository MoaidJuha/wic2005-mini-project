#!/usr/bin/env python3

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
    configure_vxlan
)


def main():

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

        CLI(net)

    finally:

        stop_ospf()

        net.stop()


if __name__ == "__main__":

    setLogLevel("info")

    main()