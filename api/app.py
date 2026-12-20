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

from flask import Flask, jsonify, request

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from security.api_guard import (
    init_api_security,
    require_role,
    validate_acl_payload,
)

STATE_PATH = Path(os.environ.get("TERAS_STATE_PATH", "/tmp/teras-hub/state.json"))
HISTORY_PATH = Path(os.environ.get("TERAS_HISTORY_PATH", "/tmp/teras-hub/history.jsonl"))
DEFAULT_ACL = {"backend": "static", "port": 8081}


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _ensure_dirs():
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    HISTORY_PATH.parent.mkdir(parents=True, exist_ok=True)


def _read_state():
    if not STATE_PATH.exists():
        data = {"version": 0, "acl": dict(DEFAULT_ACL), "updated_at": _now()}
        STATE_PATH.write_text(json.dumps(data, indent=2))
        return data
    return json.loads(STATE_PATH.read_text())


def _write_state(data):
    STATE_PATH.write_text(json.dumps(data, indent=2))


def _append_history(entry):
    _ensure_dirs()
    with open(HISTORY_PATH, "a") as f:
        f.write(json.dumps(entry) + "\n")


@contextmanager
def state_lock(write=False):
    _ensure_dirs()
    lock_path = STATE_PATH.with_suffix(".lock")
    with open(lock_path, "a+") as lockf:
        fcntl.flock(lockf, fcntl.LOCK_EX if write else fcntl.LOCK_SH)
        try:
            yield _read_state()
        finally:
            fcntl.flock(lockf, fcntl.LOCK_UN)


def _try_apply_acl(backend, port):
    try:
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


def create_app():
    app = Flask(__name__)
    init_api_security(app)

    @app.get("/health")
    def health():
        return jsonify({"status": "ok"}), 200

    @app.get("/state")
    @require_role("reader", "operator", "remediator")
    def get_state():
        with state_lock() as data:
            return jsonify({
                "version": data["version"],
                "acl": data["acl"],
                "updated_at": data["updated_at"],
            }), 200

    @app.post("/apply")
    @require_role("operator", "remediator")
    def post_apply():
        body = request.get_json(silent=True)
        if not isinstance(body, dict) or "acl" not in body:
            return jsonify({"error": "invalid_body"}), 400
        ok_acl, err_acl, clean = validate_acl_payload(body["acl"])
        if not ok_acl:
            return jsonify({"error": "invalid_acl", "detail": err_acl}), 400
        new_acl = {"backend": clean["backend"], "port": clean["port"]}
        raw_version = request.headers.get("If-Match", "").strip('"')
        allow_unsafe = os.environ.get("TERAS_ALLOW_UNSAFE_APPLY", "") == "1"
        try:
            want = int(raw_version) if raw_version else None
        except ValueError:
            want = None
        if want is None and not allow_unsafe:
            return jsonify({"error": "if_match_required"}), 428

        with state_lock(write=True) as data:
            if want is not None and want != data["version"]:
                _append_history({
                    "ts": _now(), "event": "apply", "accepted": False,
                    "reason": "stale_version",
                    "got_version": want, "current_version": data["version"],
                })
                return jsonify({
                    "error": "conflict",
                    "current_version": data["version"],
                    "current_acl": data["acl"],
                }), 409
            if new_acl == data["acl"]:
                _append_history({
                    "ts": _now(), "event": "apply", "accepted": True,
                    "no_op": True, "version": data["version"],
                })
                return jsonify({
                    "version": data["version"], "acl": data["acl"], "no_op": True,
                }), 200

            applied, acl_err = _try_apply_acl(new_acl["backend"], new_acl["port"])
            data["version"] += 1
            data["acl"] = new_acl
            data["updated_at"] = _now()
            data["last_apply_ok"] = applied
            data["last_apply_error"] = acl_err
            _write_state(data)
            _append_history({
                "ts": _now(), "event": "apply", "accepted": True,
                "version_from": want, "version_to": data["version"],
                "acl": new_acl, "acl_apply_ok": applied,
                "unsafe_bypass": want is None,
            })
            return jsonify({
                "version": data["version"], "acl": new_acl,
                "acl_apply_ok": applied,
            }), 200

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
    @require_role("operator", "remediator")
    def post_acl():
        body = request.get_json(silent=True)
        ok_acl, err_acl, clean = validate_acl_payload(body)
        if not ok_acl:
            return jsonify({"error": "invalid_payload", "detail": err_acl}), 400
        new_acl = {"backend": clean["backend"], "port": clean["port"]}
        applied, acl_err = _try_apply_acl(new_acl["backend"], new_acl["port"])
        with state_lock(write=True) as data:
            if new_acl == data["acl"]:
                return jsonify({"status": "no_op", "acl": new_acl}), 200
            data["version"] += 1
            data["acl"] = new_acl
            data["updated_at"] = _now()
            data["last_apply_ok"] = applied
            data["last_apply_error"] = acl_err
            _write_state(data)
            _append_history({
                "ts": _now(), "event": "acl_apply",
                "version_to": data["version"], "acl": new_acl,
                "acl_apply_ok": applied,
            })
            return jsonify({
                "status": "applied", "acl": new_acl, "version": data["version"],
            }), 200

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
