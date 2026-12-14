#!/usr/bin/env python3
"""Lightweight C4 control-plane Flask API shim protected by C6 security middleware."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
from typing import Callable

from flask import Flask, g, jsonify, request

REPO_ROOT = Path(__file__).resolve().parents[1]
ACCESS_CONTROL_DIR = REPO_ROOT / "access-control"
for path in (str(REPO_ROOT), str(ACCESS_CONTROL_DIR)):
    if path not in sys.path:
        sys.path.insert(0, path)

import acl  # noqa: E402
from security.api_guard import (  # noqa: E402
    SecurityState,
    init_api_security,
    require_role,
    validate_acl_payload,
)


STATE_PATH = Path(os.environ.get("TERAS_STATE_PATH", "/var/run/teras-hub/state.json"))


def resolve_sensor_pid(provider: Callable[[], int] | None = None) -> int | None:
    """Resolve the running Mininet sensor namespace PID from provider, env, or state file."""
    if provider is not None:
        return int(provider())
    env_pid = os.environ.get("TERAS_SENSOR_PID", "").strip()
    if env_pid:
        return int(env_pid)
    if STATE_PATH.exists():
        try:
            data = json.loads(STATE_PATH.read_text(encoding="utf-8"))
            pid = data.get("nodes", {}).get("sensor")
            if pid:
                return int(pid)
        except (OSError, json.JSONDecodeError, ValueError):
            return None
    return None


def create_app(
    enable_security: bool = True,
    sensor_pid_provider: Callable[[], int] | None = None,
    tokens: dict[str, str] | None = None,
    audit_log_path: Path | None = None,
    rate_limit_max: int | None = None,
    rate_limit_window_sec: float | None = None,
) -> Flask:
    """Create the C4 reference Flask API with toggleable C6 protection (for before/after demos)."""
    app = Flask(__name__)
    sec_state: SecurityState | None = None
    if enable_security:
        sec_state = init_api_security(
            app,
            tokens=tokens,
            audit_log_path=audit_log_path,
            rate_limit_max=rate_limit_max,
            rate_limit_window_sec=rate_limit_window_sec,
        )

    @app.get("/health")
    def health():
        return jsonify(
            {
                "status": "ok",
                "security_enabled": enable_security,
                "sensor_pid": resolve_sensor_pid(sensor_pid_provider),
            }
        ), 200

    def _get_acl():
        backend = request.args.get("backend", "static")
        if backend not in ("static", "openflow"):
            return jsonify({"error": "invalid backend"}), 400
        sensor_pid = resolve_sensor_pid(sensor_pid_provider) if backend == "static" else None
        if backend == "static" and not sensor_pid:
            return jsonify({"error": "sensor_pid unavailable"}), 503
        output = acl.read(backend, sensor_pid)
        if sec_state:
            sec_state.audit("acl_read", role=getattr(g, "api_role", "unauthenticated"), backend=backend)
        return jsonify({"backend": backend, "rules": output}), 200

    def _post_acl():
        payload = request.get_json(silent=True)
        if enable_security:
            ok, msg, clean = validate_acl_payload(payload)
            if not ok or clean is None:
                if sec_state:
                    sec_state.validation_failures_total.inc()
                    sec_state.audit(
                        "validation_failed",
                        role=getattr(g, "api_role", "unknown"),
                        error=msg,
                    )
                return jsonify({"error": "invalid_payload", "detail": msg}), 400
            backend = clean["backend"]
            port = clean["port"]
        else:
            if not isinstance(payload, dict) or "backend" not in payload or "port" not in payload:
                return jsonify({"error": "missing backend or port"}), 400
            backend = payload["backend"]
            port = int(payload["port"])

        sensor_pid = resolve_sensor_pid(sensor_pid_provider) if backend == "static" else None
        if backend == "static" and not sensor_pid:
            return jsonify({"error": "sensor_pid unavailable"}), 503

        acl.apply(backend, port, sensor_pid)
        readback = acl.read(backend, sensor_pid)
        if sec_state:
            sec_state.audit(
                "acl_applied",
                role=getattr(g, "api_role", "unauthenticated"),
                backend=backend,
                port=port,
            )
        return jsonify({"status": "applied", "backend": backend, "port": port, "rules": readback}), 200

    if enable_security:
        app.add_url_rule("/api/v1/acl", "get_acl", require_role("reader", "operator", "remediator")(_get_acl), methods=["GET"])
        app.add_url_rule("/api/v1/acl", "post_acl", require_role("operator", "remediator")(_post_acl), methods=["POST"])
    else:
        app.add_url_rule("/api/v1/acl", "get_acl", _get_acl, methods=["GET"])
        app.add_url_rule("/api/v1/acl", "post_acl", _post_acl, methods=["POST"])

    return app


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=5000)
    parser.add_argument("--insecure", action="store_true", help="Disable C6 security (baseline demo only)")
    args = parser.parse_args()

    app = create_app(enable_security=not args.insecure)
    app.run(host=args.host, port=args.port, threaded=True, use_reloader=False)


if __name__ == "__main__":
    main()
