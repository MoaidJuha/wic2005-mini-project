#!/usr/bin/env python3
"""Drop-in Flask security middleware for Teras Hub control-plane APIs (C6)."""

from __future__ import annotations

from collections import deque
from datetime import datetime, timezone
from functools import wraps
import hashlib
import hmac
import json
import os
from pathlib import Path
import threading
import time
from typing import Any, Callable

from flask import Flask, Response, current_app, g, jsonify, request
from prometheus_client import CONTENT_TYPE_LATEST, CollectorRegistry, Counter, generate_latest


DEFAULT_AUDIT_LOG = Path(os.environ.get("TERAS_SECURITY_AUDIT_LOG", "/var/log/teras-hub/security-audit.jsonl"))
ALLOWED_BACKENDS = frozenset({"static", "openflow"})
DEFAULT_ALLOWED_PORTS = frozenset({8080, 8081})
PLACEHOLDER_PREFIXES = ("replace-with-", "change-me-", "example-", "placeholder", "your-")

ROLE_ENV_VARS = {
    "reader": "TERAS_API_READER_TOKEN",
    "operator": "TERAS_API_OPERATOR_TOKEN",
    "remediator": "TERAS_API_REMEDIATOR_TOKEN",
}


def load_role_tokens(environ: dict[str, str] | None = None) -> dict[str, str]:
    """Load and validate non-placeholder Bearer tokens for each RBAC role."""
    env = environ if environ is not None else os.environ
    tokens: dict[str, str] = {}
    for role, var_name in ROLE_ENV_VARS.items():
        value = env.get(var_name, "").strip()
        if not value:
            raise RuntimeError(f"Missing required security token environment variable: {var_name}")
        if len(value) < 16 or value.lower().startswith(PLACEHOLDER_PREFIXES):
            raise RuntimeError(
                f"Refusing weak or placeholder token in {var_name} (require >= 16 random characters)"
            )
        tokens[role] = value
    return tokens


def validate_acl_payload(
    payload: Any,
    allowed_ports: frozenset[int] = DEFAULT_ALLOWED_PORTS,
) -> tuple[bool, str, dict[str, Any] | None]:
    """Strictly validate POST /api/v1/acl JSON bodies against an explicit allowlist."""
    if not isinstance(payload, dict):
        return False, "JSON body must be an object", None

    unknown_keys = set(payload.keys()) - {"backend", "port"}
    if unknown_keys:
        return False, f"Unsupported payload fields: {sorted(unknown_keys)}", None

    backend = payload.get("backend")
    if not isinstance(backend, str) or backend not in ALLOWED_BACKENDS:
        return False, f"backend must be one of {sorted(ALLOWED_BACKENDS)}", None

    port = payload.get("port")
    if isinstance(port, bool) or not isinstance(port, int) or port not in allowed_ports:
        return False, f"port must be one of {sorted(allowed_ports)}", None

    return True, "ok", {"backend": backend, "port": port}


class SecurityState:
    """Thread-safe RBAC, rate-limiter, audit-log, and Prometheus metrics state."""

    def __init__(
        self,
        tokens: dict[str, str],
        audit_log_path: Path = DEFAULT_AUDIT_LOG,
        rate_limit_max: int = 20,
        rate_limit_window_sec: float = 10.0,
    ) -> None:
        self.tokens = tokens
        self.audit_log_path = Path(audit_log_path)
        self.audit_log_path.parent.mkdir(parents=True, exist_ok=True)
        self.rate_limit_max = rate_limit_max
        self.rate_limit_window_sec = rate_limit_window_sec
        self._lock = threading.Lock()
        self._hits_by_ip: dict[str, deque[float]] = {}

        self.registry = CollectorRegistry()
        self.requests_total = Counter(
            "teras_api_requests_total",
            "Total HTTP requests handled by protected control-plane API",
            ["method", "path", "status"],
            registry=self.registry,
        )
        self.auth_failures_total = Counter(
            "teras_api_auth_failures_total",
            "Total authentication or authorization failures on protected API",
            ["reason"],
            registry=self.registry,
        )
        self.rate_limited_total = Counter(
            "teras_api_rate_limited_total",
            "Total requests rejected by sliding-window rate limiter",
            registry=self.registry,
        )
        self.validation_failures_total = Counter(
            "teras_api_validation_failures_total",
            "Total requests rejected due to invalid input payload",
            registry=self.registry,
        )

    def check_rate_limit(self, client_ip: str) -> tuple[bool, int]:
        """Return (allowed, retry_after_seconds) for the given client IP."""
        now = time.monotonic()
        cutoff = now - self.rate_limit_window_sec
        with self._lock:
            bucket = self._hits_by_ip.setdefault(client_ip, deque())
            while bucket and bucket[0] < cutoff:
                bucket.popleft()
            if len(bucket) >= self.rate_limit_max:
                retry_after = max(1, int(self.rate_limit_window_sec - (now - bucket[0])) + 1)
                return False, retry_after
            bucket.append(now)
            return True, 0

    def authenticate_token(self, presented: str) -> str | None:
        """Constant-time lookup across configured role tokens."""
        matched_role: str | None = None
        for role, expected in self.tokens.items():
            if hmac.compare_digest(presented.encode("utf-8"), expected.encode("utf-8")):
                matched_role = role
        return matched_role

    def audit(self, event: str, **details: Any) -> None:
        """Append a sanitized JSONL security event (never write raw tokens)."""
        record = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "event": event,
            "remote_addr": request.remote_addr if request else None,
            "method": request.method if request else None,
            "path": request.path if request else None,
            **details,
        }
        line = json.dumps(record) + "\n"
        with self._lock:
            with self.audit_log_path.open("a", encoding="utf-8") as fh:
                fh.write(line)


def _token_fingerprint(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()[:8]


def init_api_security(
    app: Flask,
    tokens: dict[str, str] | None = None,
    audit_log_path: Path | None = None,
    rate_limit_max: int | None = None,
    rate_limit_window_sec: float | None = None,
) -> SecurityState:
    """Attach rate limiting, security headers, audit logging, and /metrics to a Flask app."""
    resolved_tokens = tokens if tokens is not None else load_role_tokens()
    resolved_max = rate_limit_max if rate_limit_max is not None else int(os.environ.get("TERAS_API_RATE_LIMIT_MAX", "20"))
    resolved_window = (
        rate_limit_window_sec
        if rate_limit_window_sec is not None
        else float(os.environ.get("TERAS_API_RATE_LIMIT_WINDOW_SEC", "10"))
    )
    state = SecurityState(
        tokens=resolved_tokens,
        audit_log_path=audit_log_path or DEFAULT_AUDIT_LOG,
        rate_limit_max=resolved_max,
        rate_limit_window_sec=resolved_window,
    )
    app.extensions["teras_security"] = state

    @app.before_request
    def _enforce_rate_limit():
        if not request.path.startswith("/api/"):
            return None
        client_ip = request.remote_addr or "unknown"
        allowed, retry_after = state.check_rate_limit(client_ip)
        if not allowed:
            state.rate_limited_total.inc()
            state.audit("rate_limited", retry_after_sec=retry_after)
            resp = jsonify({"error": "rate_limit_exceeded", "retry_after_sec": retry_after})
            resp.status_code = 429
            resp.headers["Retry-After"] = str(retry_after)
            return resp
        return None

    @app.after_request
    def _record_metrics_and_headers(response):
        state.requests_total.labels(
            method=request.method,
            path=request.path,
            status=str(response.status_code),
        ).inc()
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/metrics")
    def security_metrics():
        return Response(generate_latest(state.registry), mimetype=CONTENT_TYPE_LATEST)

    return state


def require_role(*allowed_roles: str) -> Callable:
    """Decorator enforcing Bearer token authentication and RBAC role membership."""

    def decorator(fn: Callable) -> Callable:
        @wraps(fn)
        def wrapper(*args, **kwargs):
            state: SecurityState | None = current_app.extensions.get("teras_security")
            if state is None:
                raise RuntimeError("init_api_security(app) must be called before serving protected routes")

            auth_header = request.headers.get("Authorization", "")
            if not auth_header:
                state.auth_failures_total.labels(reason="missing_token").inc()
                state.audit("auth_failed", reason="missing_token")
                return jsonify({"error": "missing_bearer_token"}), 401

            parts = auth_header.split(None, 1)
            if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
                state.auth_failures_total.labels(reason="malformed_header").inc()
                state.audit("auth_failed", reason="malformed_header")
                return jsonify({"error": "malformed_authorization_header"}), 401

            presented = parts[1].strip()
            role = state.authenticate_token(presented)
            if role is None:
                state.auth_failures_total.labels(reason="invalid_token").inc()
                state.audit("auth_failed", reason="invalid_token", token_sha256_prefix=_token_fingerprint(presented))
                return jsonify({"error": "invalid_token"}), 401

            if role not in allowed_roles:
                state.auth_failures_total.labels(reason="insufficient_role").inc()
                state.audit("authz_denied", role=role, required_roles=list(allowed_roles))
                return jsonify({"error": "forbidden", "role": role, "required_roles": list(allowed_roles)}), 403

            g.api_role = role
            return fn(*args, **kwargs)

        return wrapper

    return decorator
