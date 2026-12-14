# C5 | Telemetry, Grafana Visualization, and Guarded Remediation

This directory implements **C5** on top of the live C2 (Mininet + FRR OSPF + VXLAN) and C3 (`nftables` sensor ACL) stack.

## Architecture

1. `monitoring/lab_runner.py`: starts the C2 topology, dual-stack `sensor` HTTP listeners (`8080`, `8081`), and C3 static `nftables` edge (`8080` allowed for `door`, blocked for `cctv` and tenants A/B), writes `/var/run/teras-hub/state.json`, and supervises `exporter.py` and `remediator.py`.
2. `monitoring/exporter.py` (`:9101/metrics`): collects underlay & VXLAN interface stats, FRR OSPF Full neighbor counts (`vtysh`), `door -> sensor` IPv4/IPv6 latency, `cctv -> sensor` block status, tenant VXLAN reachability, and C3 `nftables` counters + `teras_acl_compliant`.
3. **Prometheus (`:9090`) + Alertmanager (`:9093`)**: scrapes every 5s, debounces `SensorACLDrift` (`for: 10s`) / `SensorAccessBypass` (`for: 5s`), and dispatches webhooks for `auto_remediate="true"`.
4. `monitoring/remediator.py` (`:9102`): enforces scope cap, idempotent live re-verification, `35s` cooldown, and a `2`-retry/`300s` circuit breaker before applying remediation (either `direct` via `acl.apply` or `api` via C4 port `5000`) and writing `/var/log/teras-hub/remediation-audit.jsonl`.
5. **Grafana (`:3000`)**: auto-provisions the Prometheus datasource and `Teras Hub Network & Closed-Loop Operations` dashboard.

## Quick Start & Reproduction

```bash
cp .env.example .env
# Edit .env and set a local GRAFANA_ADMIN_PASSWORD
docker compose up -d --build
```

Run the end-to-end C5 verification suite (telemetry check, drift auto-fix, cooldown test, and circuit-breaker test):

```bash
python3 tests/test_c5.py --output evidence/c5/c5-results.json
```

Access Grafana at `http://localhost:3000` (using the credentials in `.env`), Prometheus at `http://localhost:9090`, and Alertmanager at `http://localhost:9093`.

To tear down:

```bash
docker compose down
```
