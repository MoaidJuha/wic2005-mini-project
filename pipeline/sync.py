#!/usr/bin/env python3

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import requests
import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
INTENT_YAML = REPO_ROOT / "intent" / "intent.yaml"
NETWORK_YANG = REPO_ROOT / "intent" / "network.yang"
API_URL = os.environ.get("TERAS_C4_API_URL", "http://localhost:5000")
OPERATOR_TOKEN = os.environ.get("TERAS_API_OPERATOR_TOKEN", "")
READER_TOKEN = os.environ.get("TERAS_API_READER_TOKEN", "")


def auth(token):

    return {
        "Authorization": f"Bearer {token}"
    }


def load_intent(path):
    with open(path) as f:
        return yaml.safe_load(f)


def to_json(intent):
    return {
        "network:intent": {
            "version": intent["version"],
            "tenant": [
                {
                    "id": t["id"],
                    "vni": t["vni"],
                    "subnet": t["subnet"],
                    "isolation": t["isolation"],
                    "tenants-blocked": t["tenants-blocked"],
                }
                for t in intent["tenants"]
            ],
            "acl": {
                "backend": intent["acl"]["backend"],
                "port": intent["acl"]["port"],
            },
        }
    }


def check(intent_path):
    intent = load_intent(intent_path)
    data = to_json(intent)
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
        json.dump(data, f)
        tmp = f.name
    try:
        result = subprocess.run(
            ["yanglint", "-t", "config", str(NETWORK_YANG), tmp],
            capture_output=True, text=True,
        )
        if result.returncode != 0:
            return False, (result.stderr or result.stdout).strip()
        return True, ""
    finally:
        os.unlink(tmp)


def get_state():
    r = requests.get(f"{API_URL}/state", headers=auth(READER_TOKEN), timeout=10)
    r.raise_for_status()
    return r.json()


def plan(intent, state):

    diff = {}

    if state["acl"] != intent["acl"]:

        diff["acl"] = {
            "from": state["acl"],
            "to": intent["acl"]
        }

    if not state.get("live_compliant", False):

        diff["live_drift"] = {
            "reason": state.get(
                "verification_reason",
                "Live state not verified"
            ),
            "desired": intent["acl"]
        }

    return diff


def apply(intent, state):
    r = requests.post(
        f"{API_URL}/apply",
        headers={**auth(OPERATOR_TOKEN), "If-Match": str(state["version"]),
                 "Content-Type": "application/json"},
        json={"acl": intent["acl"]},
        timeout=10,
    )
    if r.status_code == 409:
        return {"conflict": True, "current": r.json()}
    if r.status_code >= 400:
        return {"error": True, "status": r.status_code, "body": r.text}
    return r.json()


def verify(intent):

    state = get_state()

    verified = (
        state["acl"] == intent["acl"]
        and state.get("live_compliant") is True
    )

    return verified, state

def build_approval_plan(intent, state):

    return {
        "expected_version": state["version"],
        "base_acl": state["acl"],
        "base_updated_at": state["updated_at"],
        "intent": intent,
        "changes": plan(intent, state)
    }


def main():

    ap = argparse.ArgumentParser()

    ap.add_argument(
        "intent",
        nargs="?",
        default=str(INTENT_YAML)
    )

    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--plan-only", action="store_true")

    ap.add_argument(
        "--save-plan",
        type=Path,
        help="Save a version-bound configuration plan"
    )

    ap.add_argument(
        "--apply-plan",
        type=Path,
        help="Apply a previously approved plan"
    )

    args = ap.parse_args()

    if args.apply_plan and (
        args.save_plan or args.dry_run or args.plan_only
    ):
        ap.error(
            "--apply-plan cannot be combined with planning options"
        )

    # CHECK

    print(
        f"CHECK: validating {args.intent} "
        f"against {NETWORK_YANG.name}"
    )

    ok, err = check(args.intent)

    if not ok:
        print("INVALID:", err)
        return 1

    print("CHECK: ok")

    intent = load_intent(args.intent)
    state = get_state()

    print(
        f"STATE: version {state['version']}, "
        f"acl {state['acl']}"
    )

    # PLAN

    current_plan = build_approval_plan(intent, state)

    diff = current_plan["changes"]

    if diff:
        print(f"PLAN: {json.dumps(diff)}")
    else:
        print("PLAN: no changes needed (idempotent)")

    # SAVE PLAN

    if args.save_plan:

        args.save_plan.parent.mkdir(
            parents=True,
            exist_ok=True
        )

        args.save_plan.write_text(
            json.dumps(current_plan, indent=2),
            encoding="utf-8"
        )

        print(f"PLAN SAVED: {args.save_plan}")

        print(
            f"EXPECTED VERSION: "
            f"{current_plan['expected_version']}"
        )

        print("APPROVAL REQUIRED: no changes applied")

        return 0

    if args.plan_only:
        return 0

    if args.dry_run:

        print("DRY-RUN: not applying")

        return 0

    # REQUIRE AN APPROVED PLAN

    if not args.apply_plan:

        if not diff:
            return 0

        print(
            "REJECTED: an approved plan is required. "
            "Use --save-plan followed by --apply-plan."
        )

        return 5

    # READ THE APPROVED PLAN

    try:

        approved_plan = json.loads(
            args.apply_plan.read_text(
                encoding="utf-8"
            )
        )

    except (OSError, ValueError) as error:

        print(f"INVALID APPROVAL PLAN: {error}")

        return 1

    if not isinstance(approved_plan, dict):

        print("INVALID APPROVAL PLAN")

        return 1

    # VALIDATE THE APPROVED VERSION

    expected_version = approved_plan.get(
        "expected_version"
    )

    if expected_version != state["version"]:

        print("CONFLICT: approved plan is stale")

        print(
            f"APPROVED VERSION: {expected_version}"
        )

        print(
            f"CURRENT VERSION: {state['version']}"
        )

        print(
            "REJECTED: create and approve a new plan"
        )

        return 2

    # VALIDATE THE COMPLETE APPROVED PLAN

    if approved_plan != current_plan:

        print(
            "REJECTED: approved plan does not "
            "match the current intent or network state"
        )

        return 2

    print("APPROVAL VALIDATED")

    # APPROVED NO-OP

    if not diff:

        print(
            "NO-OP: approved network state "
            "already satisfied"
        )

        return 0

    # APPLY USING THE APPROVED VERSION

    result = apply(
        approved_plan["intent"],
        {
            "version": approved_plan["expected_version"]
        }
    )

    if result.get("conflict"):

        print(
            f"CONFLICT: current version "
            f"{result['current']['current_version']}"
        )

        return 2

    if result.get("error"):

        print(f"ERROR: {result}")

        return 4

    print(f"APPLIED: version {result['version']}")

    # VERIFY

    ok, checked = verify(approved_plan["intent"])

    if not ok:

        print("VERIFY FAILED:", checked)

        return 3

    print(
        f"VERIFY: ok (version {checked['version']})"
    )

    return 0

if __name__ == "__main__":
    sys.exit(main())
