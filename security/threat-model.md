# Teras Hub Threat Model & Blast-Radius Analysis (C6)

- **Owner:** Fan Chenhao (C6)
- **Scope:** Teras Hub C1–C5 infrastructure (Mininet/FRR underlay, VXLAN tenant overlays, C3 `nftables`/OpenFlow sensor ACL, C1/C4 YANG/Flask automation pipeline, and C5 Prometheus/Alertmanager/Grafana observability loop).

## 1. How API-Driven Automation Changes the Attack Surface

In a traditional CLI-managed network, changes require interactive SSH/console access to individual switches or routers, which limits throughput and isolates mistakes to one device at a time. In Teras Hub, the control plane exposes a central **Flask REST API (`:5000`)**, stores desired state in **Git/YAML (`intent.yaml`)**, and connects a **closed-loop remediator (`:9102`)** that acts autonomously on telemetry alerts.

While this makes changes auditable and repeatable, it concentrates privilege:
- **Higher blast radius per compromised call:** a single unauthenticated `POST` to the control-plane API can modify forwarding/ACL policy across the building edge immediately without touching SSH.
- **Credential-as-infrastructure risk:** Git repositories, `.env` files, and automation scripts become high-value targets for leaked PATs or API tokens.
- **Automation-amplified failure loops:** forged or noisy telemetry can trick an unguarded closed-loop remediator into repeatedly rewriting live firewall rules or oscillating state.

## 2. Threat Register (Attackers, Mistakes, and Leaked Credentials)

| ID | Category | Threat Scenario | Attack Vector / Trigger | Blast Radius | Likelihood / Impact | Implemented / Planned Controls |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **T1** | Attacker | **Unauthenticated Control-Plane API Hijack** | Attacker on management/host network sends `POST /api/v1/acl` to `:5000` without credentials, switching `sensor` allowed port or disabling protection. | **High** — Building `sensor` (`10.61.20.13`) exposed or `door` (`10.61.20.12`) locked out immediately. | High / Critical | **C6 `api_guard.py`**: Fail-closed Bearer token authentication (`401`) + Prometheus auth failure counter. |
| **T2** | Attacker | **Privilege Escalation via Shared Token** | Read-only monitoring dashboard or auditor token is used to execute state-mutating `POST` requests. | **High** — Read-only credentials gain full write control over C3/C4 policy. | Medium / High | **C6 `api_guard.py`**: Role-based access control (`reader` vs `operator` vs `remediator`), rejecting write calls with `403`. |
| **T3** | Attacker | **API Brute-Force / Control-Plane DoS** | Attacker floods `:5000/api/v1/acl` with guessed tokens or rapid policy rewrites to exhaust OVS/nftables or CPU. | **Medium** — Control-plane unavailability, noisy logs, delayed legitimate pipeline runs. | Medium / High | **C6 `api_guard.py`**: Per-IP sliding-window rate limiter (`429` + `Retry-After`) + C5 alerting on failure spikes. |
| **T4** | Attacker | **Cross-Tenant & Building Lateral Movement** | Compromised `Startup` (`a1`/`a2`) or `Research` (`b1`/`b2`) host tries to reach overlapping tenant IPs or `Building Systems` (`cctv`/`door`/`sensor`). | **High** — Unauthorized access to CCTV/door/sensor or cross-tenant data leakage. | Medium / Critical | **C2 + C3**: Independent VXLAN VNIs (`100`/`200`/`300`) + `nftables` default-drop ACL on `sensor-eth0`. |
| **T5** | Attacker | **Observability & Management Plane Exposure** | Exposed Grafana (`:3000`), Prometheus (`:9090`), or Remediator webhook (`:9102`) abused to read topology state or inject fake Alertmanager payloads. | **Medium** — Information disclosure or unauthorized remediation triggers. | Medium / Medium | **C5 + C6**: Mandatory Grafana credentials from `.env`, remediator scope cap + live re-verification before any write. |
| **T6** | Mistake | **Malformed Payload / Injection via API** | Operator or buggy script sends out-of-range port (`99999`), boolean, or shell metacharacters (`"static; id"`) in `backend`/`port`. | **Medium–High** — Broken ACL state, crashed API worker, or command injection if shell=True were used. | Medium / High | **C6 `api_guard.py` & C3**: Strict schema allowlist validation (`400`) + subprocess argument arrays (`shell=False`). |
| **T7** | Mistake | **Invalid Intent / Out-of-Band Manual Drift** | Engineer edits `intent.yaml` with bad VNI/port or runs `nft`/`ip` manually on `sensor`, bypassing the pipeline. | **Medium** — Silent drift breaks isolation (`cctv -> sensor`) or causes outage. | High / High | **C1 + C4 + C5**: YANG/yanglint pre-flight rejection, pipeline drift detection, and C5 `SensorACLDrift` auto-remediation. |
| **T8** | Mistake | **Runaway Closed-Loop Oscillation** | Persistent hardware/kernel fault keeps triggering Alertmanager webhooks, causing continuous firewall reloads. | **High** — Self-inflicted control-plane thrashing and noisy downtime. | Medium / High | **C5 `remediator.py`**: `for` debounce, `35s` cooldown, and `2`-retry/`300s` circuit breaker (`RemediationCircuitBreakerOpen`). |
| **T9** | Leaked Credential | **GitHub PAT or API Token Committed to Repo** | Developer pastes PAT, `.env`, or private key into code/commit and pushes to GitHub. | **Critical** — Full repository compromise and unauthorized control-plane access for anyone with repo read access. | High / Critical | **C6 `check_secrets.py` + `.gitignore`**: Automated secret scanner (`--staged` / `--path`) + `.env` ignored + `.env.example` placeholders only. |
| **T10** | Leaked Credential | **Weak / Hardcoded Default Secrets** | Services start with hardcoded fallback passwords/tokens (`admin`/`secret`) when environment variables are omitted. | **High** — Predictable credentials allow trivial takeover of Grafana or API. | High / High | **C5 + C6**: Compose requires `GRAFANA_ADMIN_PASSWORD` via `.env`; `api_guard.py` refuses to boot on missing, `<16`-char, or placeholder tokens. |

## 3. Demonstrated Protections (C6 Deliverables)

To move beyond paper analysis, C6 implements and demonstrates **two complementary protections** directly integrated with C3 and C5:
1. **Control-Plane API Security Middleware (`security/api_guard.py` + `security/c4_api_shim.py`):**
   - Enforces fail-closed env-loaded RBAC Bearer tokens (`401`/`403`), strict payload allowlists (`400`), per-IP sliding-window rate limiting (`429`), sanitized JSONL audit logging, and Prometheus security metrics (`/metrics`).
2. **Repository Secret-Leak Hygiene (`security/check_secrets.py`):**
   - Scans staged diffs or workspace trees for GitHub PATs, private keys, tracked `.env` files, and hardcoded credentials before commits reach GitHub.
