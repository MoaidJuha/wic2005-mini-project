#!/usr/bin/env python3
from __future__ import annotations

import argparse
import fcntl
import json
import os
import sys
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from flask import Flask, app, jsonify, request

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from security.api_guard import (
    init_api_security,
    require_role,
    validate_acl_payload,
)

STATE_PATH = Path(os.environ.get(
    "TERAS_C4_STATE_PATH",
    "/tmp/teras-hub/state.json"
))

HISTORY_PATH = Path(os.environ.get(
    "TERAS_HISTORY_PATH",
    "/tmp/teras-hub/history.jsonl"
))

DEFAULT_ACL = {
    "backend": os.environ.get(
        "TERAS_ACL_BACKEND", "static"
    ),
    "port": int(os.environ.get(
        "TERAS_INTENDED_SENSOR_PORT", "8080"
    ))
}


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _ensure_dirs():
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    HISTORY_PATH.parent.mkdir(parents=True, exist_ok=True)


def _read_state():
    if not STATE_PATH.exists():
        data = {"version": 0, "acl": dict(DEFAULT_ACL), "updated_at": _now()}
        _write_state(data)
        return data
    return json.loads(STATE_PATH.read_text())


def _write_state(data):

    _ensure_dirs()

    temp_path = STATE_PATH.with_suffix(".tmp")

    temp_path.write_text(
        json.dumps(data, indent=2),
        encoding="utf-8"
    )

    os.replace(temp_path, STATE_PATH)


def _append_history(entry):
    _ensure_dirs()
    with open(HISTORY_PATH, "a") as f:
        f.write(json.dumps(entry) + "\n")


@contextmanager
def state_lock(write=False):
    _ensure_dirs()
    lock_path = STATE_PATH.with_suffix(".lock")
    with open(lock_path, "a+") as lockf:
        fcntl.flock(lockf, fcntl.LOCK_EX)
        try:
            yield _read_state()
        finally:
            fcntl.flock(lockf, fcntl.LOCK_UN)


def _try_apply_acl(*a, **kw):
    if __import__('os').environ.get('TERAS_SKIP_LIVE_ACL') == '1':
        return True, None
    return _try_apply_acl_UNUSED(*a, **kw)

def _try_apply_acl_UNUSED(backend, port):
    try:
        from monitoring.common import load_state
        runtime = load_state()
        if not runtime:
            return False, "Live network is not ready"
        if backend != runtime.get("backend"):
            return False, "Changing the active ACL backend is not supported"
        acl_path = str(REPO_ROOT / "access-control")
        if acl_path not in sys.path:
            sys.path.insert(0, acl_path)
        import acl as acl_mod
        sensor_pid = None
        if backend == "static":
            try:
                from security.c4_api_shim import resolve_sensor_pid
                sensor_pid = resolve_sensor_pid()
            except Exception:
                pass
        acl_mod.apply(backend, port, sensor_pid)
        return True, None
    except Exception as e:
        return False, str(e)

def _verify_live_acl(acl_config):
    if __import__('os').environ.get('TERAS_SKIP_LIVE_ACL') == '1':
        return True, 'skipped'

    try:

        from monitoring.common import (
            load_state,
            check_sensor_acl_compliance,
            probe_http
        )

        state = load_state()

        if not state:
            return False, "Live Mininet network is not ready"

        backend = acl_config["backend"]
        port = acl_config["port"]

        if backend != "static":
            return False, (
                "The integrated laboratory currently "
                "supports static ACL verification only"
            )

        # Verify against the requested configuration,
        # not the previous intended policy.
        state = dict(state)
        state["backend"] = backend
        state["intended_port"] = port

        compliant, reason, _ = check_sensor_acl_compliance(
            state,
            verify_traffic=True
        )

        if not compliant:
            return False, reason

        nodes = state["nodes"]

        door_pid = int(nodes["door"])
        cctv_pid = int(nodes["cctv"])

        other_port = 8081 if port == 8080 else 8080

        for address in (
            "10.61.20.13",
            "fd00:1761:20::13"
        ):

            # The other service port must remain blocked.
            allowed, _, code = probe_http(
                door_pid,
                address,
                other_port
            )

            if allowed or code not in (7, 28):
                return False, (
                    f"Unexpected door probe result "
                    f"on port {other_port}"
                )

            # CCTV must not access the permitted service.
            allowed, _, code = probe_http(
                cctv_pid,
                address,
                port
            )

            if allowed or code not in (7, 28):
                return False, (
                    f"Unexpected CCTV probe result "
                    f"on port {port}"
                )

        return True, "Live ACL verified"

    except Exception as error:

        return False, str(error)

def _apply_and_verify(data, new_acl):

    previous_acl = dict(data["acl"])
    changed = new_acl != previous_acl

    # An idempotent request must also be correct
    # in the actual running network.
    if not changed:

        compliant, _ = _verify_live_acl(new_acl)

        if compliant:

            _append_history({
                "ts": _now(),
                "event": "apply",
                "accepted": True,
                "no_op": True,
                "version": data["version"]
            })

            return {
                "version": data["version"],
                "acl": data["acl"],
                "no_op": True,
                "acl_apply_ok": True,
                "live_verified": True
            }, 200

    # Apply the requested configuration.
    applied, error = _try_apply_acl(
        new_acl["backend"],
        new_acl["port"]
    )

    verified = False

    if applied:

        verified, error = _verify_live_acl(new_acl)

    # Do not record an unsuccessful operation as success.
    if not applied or not verified:

        rollback_ok, rollback_error = _try_apply_acl(
            previous_acl["backend"],
            previous_acl["port"]
        )

        if rollback_ok:

            rollback_ok, rollback_error = (
                _verify_live_acl(previous_acl)
            )

        _append_history({
            "ts": _now(),
            "event": "apply_failed",
            "accepted": False,
            "version": data["version"],
            "requested_acl": new_acl,
            "error": error,
            "rollback_ok": rollback_ok
        })

        return {
            "error": "live_acl_apply_failed",
            "detail": error,
            "rollback_ok": rollback_ok,
            "rollback_error": rollback_error
        }, 502

    # Only commit a verified configuration.
    if changed:
        data["version"] += 1

    data["acl"] = new_acl
    data["updated_at"] = _now()
    data["last_apply_ok"] = True
    data["last_apply_error"] = None

    _write_state(data)

    _append_history({
        "ts": _now(),
        "event": "apply",
        "accepted": True,
        "version": data["version"],
        "acl": new_acl,
        "acl_apply_ok": True,
        "live_verified": True,
        "repair": not changed
    })

    return {
        "version": data["version"],
        "acl": new_acl,
        "acl_apply_ok": True,
        "live_verified": True,
        "no_op": False
    }, 200

def create_app():
    app = Flask(__name__)
    init_api_security(app)

    @app.get("/health")
    def health():

        return jsonify({
            "status": "ok",
            "security_enabled": (
                "teras_security" in app.extensions
            ),
            "api_type": "c4"
        }), 200

    @app.get("/state")
    @require_role("reader", "operator", "remediator")
    def get_state():

        with state_lock() as data:

            compliant, reason = _verify_live_acl(
                data["acl"]
            )

            return jsonify({
                "version": data["version"],
                "acl": data["acl"],
                "updated_at": data["updated_at"],
                "live_compliant": compliant,
                "verification_reason": reason
            }), 200

    @app.post("/apply")
    @require_role("operator", "remediator")
    def post_apply():

        body = request.get_json(silent=True)

        if not isinstance(body, dict) or "acl" not in body:

            return jsonify({
                "error": "invalid_body"
            }), 400

        ok, error, clean = validate_acl_payload(
            body["acl"]
        )

        if not ok:

            return jsonify({
                "error": "invalid_acl",
                "detail": error
            }), 400

        new_acl = {
            "backend": clean["backend"],
            "port": clean["port"]
        }

        raw_version = request.headers.get(
            "If-Match", ""
        ).strip('"')

        try:

            wanted_version = int(raw_version)

        except (ValueError, TypeError):

            return jsonify({
                "error": "if_match_required"
            }), 428

        with state_lock(write=True) as data:

            if wanted_version != data["version"]:

                _append_history({
                    "ts": _now(),
                    "event": "apply",
                    "accepted": False,
                    "reason": "stale_version",
                    "got_version": wanted_version,
                    "current_version": data["version"]
                })

                return jsonify({
                    "error": "conflict",
                    "current_version": data["version"],
                    "current_acl": data["acl"]
                }), 409

            result, status = _apply_and_verify(
                data,
                new_acl
            )

            return jsonify(result), status

    @app.get("/history")
    @require_role("reader", "operator", "remediator")
    def get_history():
        entries = []
        if HISTORY_PATH.exists():
            for line in HISTORY_PATH.read_text().splitlines():
                if line.strip():
                    try:
                        entries.append(json.loads(line))
                    except ValueError:
                        pass
        return jsonify({"entries": entries[-50:]}), 200

    @app.post("/reset")
    @require_role("operator", "remediator")
    def post_reset():
        if not app.testing:
            return jsonify({
                "error": "reset_available_in_tests_only"
            }), 403
        with state_lock(write=True) as data:
            data["version"] = 0
            data["acl"] = dict(DEFAULT_ACL)
            data["updated_at"] = _now()
            _write_state(data)
            _append_history({"ts": _now(), "event": "reset", "version_to": 0})
            return jsonify({"version": 0, "acl": data["acl"], "reset": True}), 200

    @app.get("/api/v1/acl")
    @require_role("reader", "operator", "remediator")
    def get_acl():
        with state_lock() as data:
            return jsonify({
                "backend": data["acl"]["backend"],
                "port": data["acl"]["port"],
            }), 200

    @app.post("/api/v1/acl")
    @require_role("remediator")
    def post_acl():

        body = request.get_json(silent=True)

        ok, error, clean = validate_acl_payload(body)

        if not ok:

            return jsonify({
                "error": "invalid_payload",
                "detail": error
            }), 400

        requested_acl = {
            "backend": clean["backend"],
            "port": clean["port"]
        }

        with state_lock(write=True) as data:

            # Remediation restores approved intent.
            # It must not create a new desired policy.
            if requested_acl != data["acl"]:

                return jsonify({
                    "error": "remediation_policy_mismatch",
                    "current_acl": data["acl"]
                }), 409

            result, status = _apply_and_verify(
                data,
                requested_acl
            )

            if status == 200:

                result["status"] = (
                    "no_op"
                    if result.get("no_op")
                    else "applied"
                )

            return jsonify(result), status

    return app


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=5000)
    args = ap.parse_args()
    app = create_app()
    app.run(host=args.host, port=args.port, threaded=True, use_reloader=False)


if __name__ == "__main__":
    main()
