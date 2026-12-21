#!/usr/bin/env python3

import argparse
import json
import os
import subprocess
import sys

from pathlib import Path
from tempfile import TemporaryDirectory

import requests
import yaml


ROOT = Path(__file__).resolve().parents[1]

API_URL = os.environ.get(
    "TERAS_C4_API_URL",
    "http://localhost:5000"
)

READER_TOKEN = os.environ["TERAS_API_READER_TOKEN"]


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


def run_pipeline(pipeline, *arguments):

    command = [
        sys.executable,
        str(pipeline),
        *map(str, arguments)
    ]

    result = subprocess.run(
        command,
        cwd=ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        timeout=60
    )

    print(result.stdout)
    print(f"EXIT CODE: {result.returncode}")

    return result


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--pipeline",
        type=Path,
        default=ROOT / "pipeline" / "sync.py"
    )

    parser.add_argument(
        "--legacy",
        action="store_true"
    )

    args = parser.parse_args()

    pipeline = args.pipeline.resolve()

    print("=" * 50)
    print("CURVEBALL PIPELINE REGRESSION TEST")
    print("=" * 50)

    initial = get_state()

    assert initial["acl"]["port"] == 8080
    assert initial["live_compliant"] is True

    version = initial["version"]

    with TemporaryDirectory() as directory:

        directory = Path(directory)

        intent_a = directory / "contractor-a.yaml"
        intent_b = directory / "contractor-b.yaml"

        plan_a = directory / "plan-a.json"
        plan_b = directory / "plan-b.json"

        with open(ROOT / "intent" / "intent.yaml") as file:
            intent = yaml.safe_load(file)

        intent["acl"]["port"] = 8081

        intent_a.write_text(
            yaml.safe_dump(intent),
            encoding="utf-8"
        )

        intent["acl"]["port"] = 8080

        intent_b.write_text(
            yaml.safe_dump(intent),
            encoding="utf-8"
        )

        # Both contractors prepare their plans.

        print("\nTEST 1: Prepare both plans")

        if args.legacy:

            result_a = run_pipeline(
                pipeline,
                intent_a,
                "--plan-only"
            )

            result_b = run_pipeline(
                pipeline,
                intent_b,
                "--plan-only"
            )

        else:

            result_a = run_pipeline(
                pipeline,
                intent_a,
                "--save-plan",
                plan_a
            )

            result_b = run_pipeline(
                pipeline,
                intent_b,
                "--save-plan",
                plan_b
            )

            saved_a = json.loads(plan_a.read_text())
            saved_b = json.loads(plan_b.read_text())

            assert saved_a["expected_version"] == version
            assert saved_b["expected_version"] == version

        assert result_a.returncode == 0
        assert result_b.returncode == 0

        assert get_state()["version"] == version

        print("PASS: Both contractors planned from the same state")

        # Ensure direct application without approval is blocked.

        if not args.legacy:

            print("\nTEST 2: Missing approval")

            result = run_pipeline(
                pipeline,
                intent_a
            )

            assert result.returncode == 5
            assert get_state()["version"] == version

            print("PASS: Unapproved change rejected")

        # Contractor A applies first.

        print("\nTEST 3: Apply Contractor A")

        if args.legacy:

            result = run_pipeline(
                pipeline,
                intent_a
            )

        else:

            result = run_pipeline(
                pipeline,
                intent_a,
                "--apply-plan",
                plan_a
            )

        assert result.returncode == 0

        state = get_state()

        assert state["version"] == version + 1
        assert state["acl"]["port"] == 8081
        assert state["live_compliant"] is True

        print("PASS: Contractor A applied successfully")

        # Contractor B submits the outdated plan.

        print("\nTEST 4: Reject Contractor B's stale approval")

        if args.legacy:

            result = run_pipeline(
                pipeline,
                intent_b
            )

        else:

            result = run_pipeline(
                pipeline,
                intent_b,
                "--apply-plan",
                plan_b
            )

        final_state = get_state()

        print(json.dumps(final_state, indent=2))

        assert result.returncode == 2, (
            "STALE APPROVAL ACCEPTED: "
            "the pipeline did not reject Contractor B"
        )

        assert final_state["version"] == version + 1

        assert final_state["acl"]["port"] == 8081, (
            "LOST UPDATE: Contractor A's configuration "
            "was overwritten"
        )

        assert final_state["live_compliant"] is True

        print("PASS: Stale approval rejected")
        print("PASS: Contractor A's configuration preserved")

        # Contractor B generates a fresh plan.

        print("\nTEST 5: Fresh sequential approval")

        result = run_pipeline(
            pipeline,
            intent_b,
            "--save-plan",
            plan_b
        )

        assert result.returncode == 0

        result = run_pipeline(
            pipeline,
            intent_b,
            "--apply-plan",
            plan_b
        )

        assert result.returncode == 0

        final_state = get_state()

        assert final_state["version"] == version + 2
        assert final_state["acl"]["port"] == 8080
        assert final_state["live_compliant"] is True

        print("PASS: Fresh approval accepted")
        print("PASS: Original configuration restored")

    print("\nALL CURVEBALL REGRESSION TESTS PASSED")


if __name__ == "__main__":
    main()