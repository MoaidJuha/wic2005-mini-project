#!/usr/bin/env python3

import os
import json
import requests

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier


API_URL = os.environ.get(
    "TERAS_C4_API_URL",
    "http://localhost:5000"
)

READER_TOKEN = os.environ["TERAS_API_READER_TOKEN"]
OPERATOR_TOKEN = os.environ["TERAS_API_OPERATOR_TOKEN"]


def get_state():

    response = requests.get(
        f"{API_URL}/state",
        headers={
            "Authorization": f"Bearer {READER_TOKEN}"
        },
        timeout=30
    )

    response.raise_for_status()

    return response.json()


def apply_change(port, version):

    response = requests.post(
        f"{API_URL}/apply",
        headers={
            "Authorization": f"Bearer {OPERATOR_TOKEN}",
            "If-Match": str(version)
        },
        json={
            "acl": {
                "backend": "static",
                "port": port
            }
        },
        timeout=30
    )

    return {
        "status": response.status_code,
        "body": response.json()
    }


def main():

    print("=" * 50)
    print("TERAS HUB LIVE CURVEBALL TEST")
    print("=" * 50)

    # Both contractors read the starting state.

    state_a = get_state()
    state_b = get_state()

    assert state_a["version"] == state_b["version"]
    assert state_a["acl"]["port"] == 8080
    assert state_a["live_compliant"] is True

    version = state_a["version"]

    print("\nStarting network state:")
    print(json.dumps(state_a, indent=2))

    print("\nContractor A requests port 8081")
    print("Contractor B requests port 8080")

    barrier = Barrier(2)

    def contractor(port, version):

        barrier.wait(timeout=10)

        return apply_change(port, version)

    # Submit both requests concurrently.

    with ThreadPoolExecutor(max_workers=2) as executor:

        future_a = executor.submit(
            contractor,
            8081,
            version
        )

        future_b = executor.submit(
            contractor,
            8080,
            version
        )

        result_a = future_a.result()
        result_b = future_b.result()

    print("\nContractor A result:")
    print(json.dumps(result_a, indent=2))

    print("\nContractor B result:")
    print(json.dumps(result_b, indent=2))

    final_state = get_state()

    print("\nFinal network state:")
    print(json.dumps(final_state, indent=2))

    # Contractor A must successfully change the port.

    assert result_a["status"] == 200

    # Contractor B must either be rejected as stale
    # or have completed a no-op before Contractor A.

    if result_b["status"] == 409:

        print("\nPASS: Stale approval rejected")

    elif result_b["status"] == 200:

        assert result_b["body"].get("no_op") is True
        assert result_b["body"]["version"] == version

        print("\nPASS: Contractor B completed a valid no-op")

    else:

        raise AssertionError(
            "Unexpected Contractor B response"
        )

    assert final_state["version"] == version + 1
    assert final_state["acl"]["port"] == 8081
    assert final_state["live_compliant"] is True

    print("PASS: No configuration change silently lost")
    print("PASS: Live network matches the approved policy")

    # Explicitly submit the original stale approval again.

    stale_result = apply_change(8080, version)

    assert stale_result["status"] == 409

    print("\nPASS: Reusing an outdated approval is rejected")

    # Sequential comparison: Contractor B reads
    # the updated state before submitting a new plan.

    updated_state = get_state()

    sequential_result = apply_change(
        8080,
        updated_state["version"]
    )

    print("\nSequential application result:")
    print(json.dumps(sequential_result, indent=2))

    assert sequential_result["status"] == 200

    restored_state = get_state()

    assert restored_state["acl"]["port"] == 8080
    assert restored_state["live_compliant"] is True
    assert restored_state["version"] == version + 2

    print("\nPASS: Fresh sequential approval accepted")
    print("PASS: Original ACL policy restored")

    print("\nALL LIVE CURVEBALL CHECKS PASSED")


if __name__ == "__main__":
    main()