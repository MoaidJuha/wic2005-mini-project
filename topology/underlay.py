#!/usr/bin/env python3

from mininet.net import Mininet
from mininet.node import Node
from mininet.link import TCLink
from mininet.cli import CLI
from mininet.log import setLogLevel, info


class LinuxRouter(Node):

    def config(self, **params):

        super().config(**params)

        # Enable IPv4 routing
        self.cmd("sysctl -w net.ipv4.ip_forward=1")

    def terminate(self):

        self.cmd("sysctl -w net.ipv4.ip_forward=0")

        super().terminate()


def configure_interface(node, interface, ip_address):

    node.cmd(f"ip addr flush dev {interface}")

    node.cmd(
        f"ip addr add {ip_address} dev {interface}"
    )

    node.cmd(f"ip link set {interface} up")


def configure_loopback(node, ip_address):

    node.cmd("ip link set lo up")

    node.cmd(
        f"ip addr add {ip_address} dev lo"
    )


def build_underlay(net):

    # ==========================================
    # 1. Create routers
    # ==========================================

    info("*** Creating underlay routers\n")

    hv1 = net.addHost(
        "hv1",
        cls=LinuxRouter,
        ip=None
    )

    hv2 = net.addHost(
        "hv2",
        cls=LinuxRouter,
        ip=None
    )

    hv3 = net.addHost(
        "hv3",
        cls=LinuxRouter,
        ip=None
    )

    # ==========================================
    # 2. Primary connection
    # ==========================================

    info("*** Creating primary path: hv1 <-> hv2\n")

    net.addLink(
        hv1,
        hv2,
        intfName1="hv1-eth0",
        intfName2="hv2-eth0",
        bw=100,
        delay="1ms"
    )

    # ==========================================
    # 3. Backup connection: hv1 <-> hv3
    # ==========================================

    info("*** Creating backup path: hv1 <-> hv3\n")

    net.addLink(
        hv1,
        hv3,
        intfName1="hv1-eth1",
        intfName2="hv3-eth0",
        bw=100,
        delay="1ms"
    )

    # ==========================================
    # 4. Backup connection: hv2 <-> hv3
    # ==========================================

    info("*** Creating backup path: hv2 <-> hv3\n")

    net.addLink(
        hv2,
        hv3,
        intfName1="hv2-eth1",
        intfName2="hv3-eth1",
        bw=100,
        delay="1ms"
    )

    return hv1, hv2, hv3


def configure_underlay(hv1, hv2, hv3):

    info("*** Configuring underlay IPv4 addresses\n")

    # hv1
    configure_interface(
        hv1, "hv1-eth0", "10.61.1.1/30"
    )

    configure_interface(
        hv1, "hv1-eth1", "10.61.1.5/30"
    )

    # hv2
    configure_interface(
        hv2, "hv2-eth0", "10.61.1.2/30"
    )

    configure_interface(
        hv2, "hv2-eth1", "10.61.1.9/30"
    )

    # hv3
    configure_interface(
        hv3, "hv3-eth0", "10.61.1.6/30"
    )

    configure_interface(
        hv3, "hv3-eth1", "10.61.1.10/30"
    )

    # Configure loopback addresses
    info("*** Configuring loopback addresses\n")

    configure_loopback(
        hv1, "10.61.255.1/32"
    )

    configure_loopback(
        hv2, "10.61.255.2/32"
    )

    configure_loopback(
        hv3, "10.61.255.3/32"
    )

    info("*** Underlay configuration completed\n")


def main():

    net = Mininet(
        controller=None,
        link=TCLink,
        build=False
    )

    try:

        hv1, hv2, hv3 = build_underlay(net)

        net.build()

        net.start()

        configure_underlay(hv1, hv2, hv3)

        info("\n")
        info("====================================\n")
        info("       TERAS HUB UNDERLAY NETWORK   \n")
        info("====================================\n")
        info("Primary path: hv1 <-> hv2\n")
        info("Backup path : hv1 <-> hv3 <-> hv2\n")
        info("====================================\n")
        info("\n")

        CLI(net)

    finally:

        info("*** Cleaning up network\n")

        net.stop()


if __name__ == "__main__":

    setLogLevel("info")

    main()