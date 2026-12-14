# ADR 005 | Telemetry, Visualization, and Guarded Closed-Loop Remediation (C5)

- **Status:** Accepted
- **Owner:** Fan Chenhao (C5)
- **Date:** 2026-12-15

## 1. Context

Teras Hub requires continuous visibility into its live Mininet/FRR/VXLAN/ACL network and one automated remediation loop that recovers from an unexpected fault without amplifying damage if a failure persists. Specifically, C3 protects the building `sensor` (`10.61.20.13` / `fd00:1761:20::13`) so only `door` can reach TCP `8080`, while `cctv` and other tenants (`a1`, `b1`) remain blocked. If that `nftables` policy (`table inet teras_c3`) is accidentally flushed or tampered with, the building sensor becomes exposed or unreachable until fixed.

## 2. Options Considered

1. **Prometheus + Alertmanager + Guarded Webhook Remediator + Grafana (Chosen)**
   - A dedicated Python exporter (`monitoring/exporter.py`) collects live Linux namespace interface/VXLAN counters, FRR OSPF Full neighbor counts (`vtysh`), dual-stack `door -> sensor` HTTP latency, `cctv -> sensor` isolation probes, and C3 `nftables` counters/compliance on port `9101`.
   - Prometheus (`9090`) scrapes metrics every 5s and evaluates `SensorACLDrift` (`for: 10s`) / `SensorAccessBypass` (`for: 5s`) to debounce transient glitches before alerting Alertmanager (`9093`).
   - Alertmanager routes `auto_remediate="true"` alerts via webhook to `monitoring/remediator.py` (`9102`), which enforces strict guardrails before restoring policy and logs every decision to JSONL. Grafana (`3000`) renders provisioned dashboards.

2. **Standalone Python Polling & Auto-Fix Script**
   - A single loop polls `nftables` and `curl` directly in Python and immediately calls `acl.apply(...)` whenever a mismatch appears, writing metrics to a flat CSV/log file.
   - Simpler deployment (no Prometheus/Alertmanager/Grafana containers), but lacks standardized time-series storage, multi-window alerting/deduplication, interactive dashboards, and easy extensibility to C6 API security metrics.

## 3. Decision and Evidence

We chose **Option 1 (Prometheus + Alertmanager + Guarded Remediator + Grafana)**, matching the repository's planned stack while enforcing five layered safety guardrails in `monitoring/remediator.py`:

1. **Debounce (`for: 10s` / `5s`)**: prevents transient startup or probe jitter from triggering fixes.
2. **Scope Cap**: acts only on `status="firing"`, `auto_remediate="true"`, `target="sensor-acl"`.
3. **Idempotent Re-Verification**: re-checks live `nftables` + traffic probes before writing; skips if already compliant (`skipped_compliant`).
4. **Cooldown (`TERAS_REMEDIATION_COOLDOWN_SEC=35`)**: blocks rapid retry thrashing if drift re-occurs immediately.
5. **Sliding-Window Circuit Breaker (`TERAS_REMEDIATION_MAX_RETRIES=2` per `300s`)**: halts auto-remediation and escalates (`RemediationCircuitBreakerOpen`) on persistent/unfixable faults until an operator resets it.

### Measured Evidence (`evidence/c5/c5-results.json` & `evidence/c5/remediation-audit.jsonl`)

Executed against the live 4-container Docker Compose stack (`tests/test_c5.py`):

| Scenario | Measured Result |
| :--- | :--- |
| **1. Telemetry & Visualization** | Grafana `11.3.1` healthy with provisioned dashboard; `12` underlay/VXLAN interfaces UP; `6` OSPF Full neighbor sessions; `door -> sensor` connect latency `0.121 ms` (IPv4) / `0.097 ms` (IPv6); `cctv_blocked=1`; `acl_compliant=1` |
| **2. Closed-Loop Remediation (Drift #1)** | After deleting `inet teras_c3`, Prometheus detected drift in `9.218 s` and full closed-loop recovery completed in `34.484 s` (apply+verify step `0.3282 s`), restoring `cctv` isolation |
| **3. Cooldown Guardrail (Drift #2)** | Immediate second fault injection was blocked once by cooldown (`skipped_cooldown_count=1`, `acl_compliant` held at `0`); after cooldown elapsed, remediation #2 succeeded (`0.3229 s`) |
| **4. Circuit Breaker (Drift #3)** | Third drift within `300 s` tripped `teras_remediation_circuit_breaker_open=1` (`circuit_breaker_opened`), capping auto-remediations at `2` and leaving network untouched until manual restore + `/admin/reset-circuit-breaker` |

## 4. Trade-Offs and Cost

- **Resource & Complexity Cost**: Running Prometheus, Alertmanager, and Grafana adds three containers and ~250 MB+ RAM overhead, plus ~34.5s end-to-end recovery latency (dominated by Prometheus scrape/eval intervals and `for:` debounce) compared to <1s in a tight Python polling loop.
- **When to Reconsider**: If sub-second hardware link failover is needed, handle it in the data/routing plane (FRR/OSPF or OpenFlow fast-failover groups), not in a control-plane observability loop. For configuration drift and policy compliance, 10–35s debounced closed-loop remediation avoids flapping and is far safer.
