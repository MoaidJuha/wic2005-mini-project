#!/usr/bin/env python3
"""Closed-loop Alertmanager webhook remediator with safety guardrails (C5)."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
import threading
import time

from flask import Flask, Response, jsonify, request
from prometheus_client import CONTENT_TYPE_LATEST, CollectorRegistry, Counter, Gauge, generate_latest
import requests

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from monitoring.common import AUDIT_LOG_PATH, acl, check_sensor_acl_compliance, load_state


LISTEN_HOST = os.environ.get("TERAS_REMEDIATOR_HOST", "0.0.0.0")
LISTEN_PORT = int(os.environ.get("TERAS_REMEDIATOR_PORT", "9102"))
REMEDIATION_MODE = os.environ.get("TERAS_REMEDIATION_MODE", "direct")
C4_API_URL = os.environ.get("TERAS_C4_API_URL", "http://127.0.0.1:5000")
COOLDOWN_SEC = float(os.environ.get("TERAS_REMEDIATION_COOLDOWN_SEC", "35"))
MAX_RETRIES = int(os.environ.get("TERAS_REMEDIATION_MAX_RETRIES", "2"))
WINDOW_SEC = float(os.environ.get("TERAS_REMEDIATION_WINDOW_SEC", "300"))

REGISTRY = CollectorRegistry()

WEBHOOKS_TOTAL = Counter(
    "teras_remediation_webhooks_total",
    "Total Alertmanager webhook alerts inspected",
    registry=REGISTRY,
)
ATTEMPTS_TOTAL = Counter(
    "teras_remediation_attempts_total",
    "Remediation outcomes by result",
    ["result"],
    registry=REGISTRY,
)
BREAKER_OPEN = Gauge(
    "teras_remediation_circuit_breaker_open",
    "Whether auto-remediation circuit breaker is open (1=open, 0=closed)",
    registry=REGISTRY,
)
COOLDOWN_REMAINING = Gauge(
    "teras_remediation_cooldown_remaining_seconds",
    "Remaining remediation cooldown window in seconds",
    registry=REGISTRY,
)
RECENT_ATTEMPTS_GAUGE = Gauge(
    "teras_remediation_recent_attempts",
    "Number of remediation attempts inside the sliding window",
    registry=REGISTRY,
)
LAST_DURATION = Gauge(
    "teras_remediation_last_duration_seconds",
    "Duration of the most recent remediation apply+verify cycle",
    registry=REGISTRY,
)


class GuardedRemediator:
    """Enforces scope, circuit breaker, cooldown, idempotency, and audit logging."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.circuit_breaker_open = False
        self.attempt_timestamps: list[float] = []
        self.last_attempt_ts: float | None = None
        AUDIT_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        self._refresh_gauges(time.monotonic())

    def _prune_window(self, now: float) -> None:
        cutoff = now - WINDOW_SEC
        self.attempt_timestamps = [ts for ts in self.attempt_timestamps if ts >= cutoff]

    def _cooldown_remaining(self, now: float) -> float:
        if self.last_attempt_ts is None:
            return 0.0
        return max(0.0, COOLDOWN_SEC - (now - self.last_attempt_ts))

    def _refresh_gauges(self, now: float) -> None:
        self._prune_window(now)
        BREAKER_OPEN.set(1 if self.circuit_breaker_open else 0)
        RECENT_ATTEMPTS_GAUGE.set(len(self.attempt_timestamps))
        COOLDOWN_REMAINING.set(round(self._cooldown_remaining(now), 2))

    def _audit(self, event: str, **details) -> None:
        record = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "event": event,
            "circuit_breaker_open": self.circuit_breaker_open,
            "recent_attempts_in_window": len(self.attempt_timestamps),
            **details,
        }
        with AUDIT_LOG_PATH.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record) + "\n")

    def _apply_policy(self, state: dict) -> None:
        backend = state.get("backend", "static")
        intended_port = int(state.get("intended_port", 8080))
        sensor_pid = int(state["nodes"]["sensor"])

        if REMEDIATION_MODE == "api":
            token = os.environ.get("TERAS_API_REMEDIATOR_TOKEN", "")
            resp = requests.post(
                f"{C4_API_URL.rstrip('/')}/api/v1/acl",
                json={"backend": backend, "port": intended_port},
                headers={"Authorization": f"Bearer {token}"} if token else {},
                timeout=8,
            )
            if not resp.ok:
                raise RuntimeError(f"C4 API returned {resp.status_code}: {resp.text}")
            return

        acl.apply(backend, intended_port, sensor_pid)

    def status(self) -> dict:
        with self._lock:
            now = time.monotonic()
            self._refresh_gauges(now)
            return {
                "status": "ok",
                "circuit_breaker_open": self.circuit_breaker_open,
                "recent_attempts": len(self.attempt_timestamps),
                "cooldown_remaining_sec": round(self._cooldown_remaining(now), 2),
                "config": {
                    "mode": REMEDIATION_MODE,
                    "cooldown_sec": COOLDOWN_SEC,
                    "max_retries": MAX_RETRIES,
                    "window_sec": WINDOW_SEC,
                },
            }

    def reset_circuit_breaker(self, reason: str = "manual_reset") -> dict:
        with self._lock:
            now = time.monotonic()
            self.circuit_breaker_open = False
            self.attempt_timestamps.clear()
            self.last_attempt_ts = None
            self._refresh_gauges(now)
            self._audit("circuit_breaker_reset", reason=reason)
            return {"status": "reset", "circuit_breaker_open": False}

    def handle_alert(self, alert: dict) -> dict:
        WEBHOOKS_TOTAL.inc()
        labels = alert.get("labels", {})
        alertname = labels.get("alertname", "unknown")
        status = alert.get("status", "unknown")

        with self._lock:
            now = time.monotonic()
            self._refresh_gauges(now)

            # Guardrail 1: Scope cap (only act on firing sensor-acl alerts)
            if (
                status != "firing"
                or labels.get("auto_remediate") != "true"
                or labels.get("target") != "sensor-acl"
            ):
                ATTEMPTS_TOTAL.labels(result="skipped_scope").inc()
                self._audit("skipped_scope", alertname=alertname, alert_status=status, labels=labels)
                return {"action": "skipped_scope", "alertname": alertname}

            # Guardrail 2: Circuit breaker short-circuit if already open
            if self.circuit_breaker_open:
                ATTEMPTS_TOTAL.labels(result="skipped_circuit_open").inc()
                self._audit("skipped_circuit_open", alertname=alertname)
                return {"action": "skipped_circuit_open", "alertname": alertname}

            state = load_state()
            if not state:
                ATTEMPTS_TOTAL.labels(result="failed").inc()
                self._audit("failed_no_lab_state", alertname=alertname)
                return {"action": "failed", "reason": "lab not ready"}

            # Guardrail 3: Live re-verification (idempotent zero-write if already healthy)
            compliant, reason, _ = check_sensor_acl_compliance(state, verify_traffic=True)
            if compliant:
                ATTEMPTS_TOTAL.labels(result="skipped_compliant").inc()
                self._audit("skipped_compliant", alertname=alertname)
                return {"action": "skipped_compliant", "alertname": alertname}

            # Guardrail 4: Max retries inside sliding window -> trip circuit breaker
            if len(self.attempt_timestamps) >= MAX_RETRIES:
                self.circuit_breaker_open = True
                BREAKER_OPEN.set(1)
                ATTEMPTS_TOTAL.labels(result="circuit_breaker_opened").inc()
                self._audit(
                    "circuit_breaker_opened",
                    alertname=alertname,
                    drift_reason=reason,
                    max_retries=MAX_RETRIES,
                    window_sec=WINDOW_SEC,
                )
                return {
                    "action": "circuit_breaker_opened",
                    "alertname": alertname,
                    "drift_reason": reason,
                }

            # Guardrail 5: Cooldown window prevents rapid thrashing
            remaining = self._cooldown_remaining(now)
            if remaining > 0:
                ATTEMPTS_TOTAL.labels(result="skipped_cooldown").inc()
                self._audit(
                    "skipped_cooldown",
                    alertname=alertname,
                    cooldown_remaining_sec=round(remaining, 2),
                )
                return {
                    "action": "skipped_cooldown",
                    "cooldown_remaining_sec": round(remaining, 2),
                }

            # Apply restoration and verify end-to-end compliance
            started = time.monotonic()
            self.attempt_timestamps.append(now)
            self.last_attempt_ts = now
            self._refresh_gauges(now)

            try:
                self._apply_policy(state)
                post_ok, post_reason, _ = check_sensor_acl_compliance(state, verify_traffic=True)
            except Exception as exc:  # noqa: BLE001
                post_ok = False
                post_reason = str(exc)

            duration = round(time.monotonic() - started, 4)
            LAST_DURATION.set(duration)

            if post_ok:
                ATTEMPTS_TOTAL.labels(result="success").inc()
                self._audit(
                    "remediation_succeeded",
                    alertname=alertname,
                    drift_reason=reason,
                    mode=REMEDIATION_MODE,
                    duration_sec=duration,
                )
                return {"action": "remediated", "duration_sec": duration}

            ATTEMPTS_TOTAL.labels(result="failed").inc()
            self._audit(
                "remediation_failed",
                alertname=alertname,
                drift_reason=reason,
                post_verify_error=post_reason,
                mode=REMEDIATION_MODE,
                duration_sec=duration,
            )
            return {"action": "failed", "reason": post_reason, "duration_sec": duration}


REMEDIATOR = GuardedRemediator()
app = Flask(__name__)


@app.get("/health")
def health():
    return jsonify(REMEDIATOR.status()), 200


@app.get("/metrics")
def metrics():
    REMEDIATOR.status()  # keep gauges fresh on every scrape
    return Response(generate_latest(REGISTRY), mimetype=CONTENT_TYPE_LATEST)


@app.post("/webhook/alert")
def webhook_alert():
    payload = request.get_json(silent=True) or {}
    alerts = payload.get("alerts")
    if not isinstance(alerts, list):
        alerts = [payload] if payload else []
    results = [REMEDIATOR.handle_alert(alert) for alert in alerts]
    return jsonify({"results": results}), 200


@app.post("/admin/reset-circuit-breaker")
def reset_breaker():
    body = request.get_json(silent=True) or {}
    reason = str(body.get("reason", "manual_reset"))
    return jsonify(REMEDIATOR.reset_circuit_breaker(reason=reason)), 200


def main() -> None:
    app.run(host=LISTEN_HOST, port=LISTEN_PORT, threaded=True, use_reloader=False)


if __name__ == "__main__":
    main()
