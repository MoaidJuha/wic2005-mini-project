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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("intent", nargs="?", default=str(INTENT_YAML))
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--plan-only", action="store_true")
    args = ap.parse_args()

    print(f"CHECK: validating {args.intent} against {NETWORK_YANG.name}")
    ok, err = check(args.intent)
    if not ok:
        print("INVALID:", err)
        return 1
    print("CHECK: ok")

    intent = load_intent(args.intent)
    state = get_state()
    print(f"STATE: version {state['version']}, acl {state['acl']}")

    diff = plan(intent, state)
    if not diff:
        print("PLAN: no changes needed (idempotent)")
        return 0
    print(f"PLAN: {json.dumps(diff)}")

    if args.plan_only:
        return 0

    if args.dry_run:
        print("DRY-RUN: not applying")
        return 0

    result = apply(intent, state)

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

    ok, checked = verify(intent)

    if not ok:
        print("VERIFY FAILED:", checked)
        return 3

    print(f"VERIFY: ok (version {checked['version']})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
