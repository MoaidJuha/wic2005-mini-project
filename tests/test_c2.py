#!/usr/bin/env python3

import subprocess
import time
import re


class C2Tests:

    def __init__(self, net):

        self.net = net
        self.passed = 0
        self.failed = 0

    def report(self, name, result):

        if result:

            print(f"[PASS] {name}")
            self.passed += 1

        else:

            print(f"[FAIL] {name}")
            self.failed += 1

    def ping_test(self, source, destination, expected=True):

        host = self.net.get(source)

        output, error, code = host.pexec(
            f"ping -c 3 -W 1 {destination}"
        )

        reachable = code == 0

        print(f"\nSource: {source}")
        print(f"Destination: {destination}")
        print(output)
        print(error)

        self.report(
            f"{source} -> {destination} "
            f"(expected reachable: {expected})",
            reachable == expected
        )

    def identity_test(self, source, destination, expected_mac):

        host = self.net.get(source)

        host.cmd(
            f"ping -c 2 -W 1 {destination}"
        )

        output = host.cmd(
            f"ip neigh show {destination}"
        )

        print(output)

        actual_mac = re.search(
            r"lladdr\s+([0-9a-fA-F:]+)",
            output
        )

        result = (
            actual_mac is not None
            and actual_mac.group(1).lower()
            == expected_mac.lower()
        )

        self.report(
            f"{source}: correct endpoint MAC "
            f"{expected_mac}",
            result
        )

    def route_test(self, source, destination, expected_gateway):

        host = self.net.get(source)

        output = host.cmd(
            f"ip route get {destination}"
        )

        print(output)

        result = f"via {expected_gateway} " in output

        self.report(
            f"{source}: route to {destination} "
            f"via {expected_gateway}",
            result
        )

    def wait_for_route(self, gateway, timeout=45):

        hv1 = self.net.get("hv1")

        deadline = time.monotonic() + timeout

        while time.monotonic() < deadline:

            output = hv1.cmd(
                "ip route get 10.61.255.2"
            )

            if f"via {gateway} " in output:
                return True

            time.sleep(0.5)

        return False

    def leakage_test(self):

        print("\n===== CROSS-TENANT PACKET LEAKAGE =====")

        a1 = self.net.get("a1")
        b2 = self.net.get("b2")

        capture = b2.popen(
            [
                "timeout", "8",
                "tcpdump",
                "-l",
                "-n",
                "-i", "b2-eth0",
                "icmp and ether src 02:00:00:01:00:11"
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True
        )

        time.sleep(1)

        # Generate traffic within Tenant A
        ping_output, _, ping_code = a1.pexec(
            "ping -c 3 -W 1 10.61.10.12"
        )

        print(ping_output)

        output, error = capture.communicate(
            timeout=12
        )

        print(output)
        print(error)

        result = (
            ping_code == 0
            and "0 packets captured" in error
        )

        self.report(
            "Tenant A ICMP traffic does not leak into Tenant B",
            result
        )

    def run(self):

        print("\n================================")
        print("TERAS HUB C2 AUTOMATED TEST")
        print("================================")

        print("\n===== SAME-TENANT CONNECTIVITY =====")

        self.ping_test("a1", "10.61.10.12")
        self.ping_test("b1", "10.61.10.12")

        self.ping_test("cctv", "10.61.20.12")
        self.ping_test("cctv", "10.61.20.13")
        self.ping_test("door", "10.61.20.13")

        print("\n===== OVERLAPPING IP IDENTITY =====")

        self.identity_test(
            "a1",
            "10.61.10.12",
            "02:00:00:01:00:12"
        )

        self.identity_test(
            "b1",
            "10.61.10.12",
            "02:00:00:02:00:12"
        )

        self.leakage_test()

        print("\n===== BUILDING SYSTEM ISOLATION =====")

        self.ping_test(
            "a1", "10.61.20.11", False
        )

        self.ping_test(
            "a2", "10.61.20.12", False
        )

        self.ping_test(
            "b1", "10.61.20.11", False
        )

        self.ping_test(
            "b2", "10.61.20.13", False
        )

        print("\n===== PRIMARY PATH =====")

        self.route_test(
            "hv1",
            "10.61.255.2",
            "10.61.1.2"
        )

        print("\n===== BACKUP PATH =====")

        try:

            self.net.configLinkStatus(
                "hv1", "hv2", "down"
            )

            self.report(
                "Backup route converged",
                self.wait_for_route("10.61.1.6")
            )

            self.route_test(
                "hv1",
                "10.61.255.2",
                "10.61.1.6"
            )

            self.ping_test("a1", "10.61.10.12")
            self.ping_test("b1", "10.61.10.12")
            self.ping_test("cctv", "10.61.20.12")

        finally:

            print("\n===== RESTORE PRIMARY PATH =====")

            self.net.configLinkStatus(
                "hv1", "hv2", "up"
            )

        self.report(
            "Primary route recovered",
            self.wait_for_route("10.61.1.2")
        )

        self.route_test(
            "hv1",
            "10.61.255.2",
            "10.61.1.2"
        )

        print("\n===== POST-FAILOVER CONNECTIVITY =====")

        self.ping_test("a1", "10.61.10.12")
        self.ping_test("b1", "10.61.10.12")
        self.ping_test("cctv", "10.61.20.12")

        print("\n===== POST-FAILOVER ISOLATION =====")

        self.ping_test(
            "a1", "10.61.20.11", False
        )

        self.ping_test(
            "b1", "10.61.20.11", False
        )

        print("\n================================")
        print("TEST SUMMARY")
        print("================================")

        print(f"Passed : {self.passed}")
        print(f"Failed : {self.failed}")
        print(f"Total  : {self.passed + self.failed}")

        return self.failed == 0