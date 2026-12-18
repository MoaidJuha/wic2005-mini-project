#!/usr/bin/env python3

import re


class IPv6Tests:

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
            f"ping -6 -c 3 -W 1 {destination}"
        )

        print(output)
        print(error)

        if expected:
            result = code == 0
        else:
            result = (
                code == 1
                or (
                    code == 2
                    and "Network is unreachable" in error
                )
            )

        self.report(
            f"{source} -> {destination}",
            result
        )

    def identity_test(self, source, destination, expected_mac):

        host = self.net.get(source)

        _, _, code = host.pexec(
            f"ping -6 -c 2 -W 1 {destination}"
        )

        output = host.cmd(
            f"ip -6 neigh show {destination}"
        )

        print(output)

        actual_mac = re.search(
            r"lladdr\s+([0-9a-fA-F:]+)",
            output
        )

        result = (
            code == 0
            and actual_mac is not None
            and actual_mac.group(1).lower()
            == expected_mac.lower()
        )

        self.report(
            f"{source}: IPv6 endpoint identity",
            result
        )

    def run(self):

        print("\n================================")
        print("TERAS HUB IPV6 AUTOMATED TEST")
        print("================================")

        print("\n===== TENANT CONNECTIVITY =====")

        self.ping_test(
            "a1",
            "fd00:1761:10::12"
        )

        self.ping_test(
            "b1",
            "fd00:1761:10::12"
        )

        self.ping_test(
            "cctv",
            "fd00:1761:20::12"
        )

        self.ping_test(
            "cctv",
            "fd00:1761:20::13"
        )

        self.ping_test(
            "door",
            "fd00:1761:20::13"
        )

        print("\n===== OVERLAPPING IPv6 IDENTITY =====")

        self.identity_test(
            "a1",
            "fd00:1761:10::12",
            "02:00:00:01:00:12"
        )

        self.identity_test(
            "b1",
            "fd00:1761:10::12",
            "02:00:00:02:00:12"
        )

        print("\n===== BUILDING ISOLATION =====")

        self.ping_test(
            "a1",
            "fd00:1761:20::11",
            False
        )

        self.ping_test(
            "b1",
            "fd00:1761:20::11",
            False
        )

        print("\n================================")
        print("IPV6 TEST SUMMARY")
        print("================================")

        print(f"Passed : {self.passed}")
        print(f"Failed : {self.failed}")
        print(f"Total  : {self.passed + self.failed}")

        return self.failed == 0