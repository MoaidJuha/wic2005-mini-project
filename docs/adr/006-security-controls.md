# ADR 006 | Control-Plane API Security Middleware and Secret Hygiene (C6)

- **Status:** Accepted
- **Owner:** Fan Chenhao (C6)
- **Date:** 2026-12-15

## 1. Context

Teras Hub centralizes network policy enforcement behind a Flask REST API (`port 5000`) and Git-managed intent files. As demonstrated in our threat model (`security/threat-model.md`), API-driven automation enlarges the blast radius of a single unauthenticated request or leaked token: any client able to reach `:5000` could immediately rewrite C3 `nftables` or OpenFlow rules for the building `sensor`, breaking `door` access or exposing `sensor` to unauthorized clients.

## 2. Options Considered

1. **Single Shared Static API Key**
   - A single `X-API-Key` environment secret checked before `/api/` routes.
   - Simple to configure, but violates least privilege: a read-only monitor or dashboard holds the exact same write power as an operator or the C5 closed-loop remediator, increasing blast radius if any consumer is compromised.

2. **Role-Scoped Bearer Token Middleware + Rate Limiting + Audit + Secret Scanner (Chosen)**
   - `security/api_guard.py` enforces fail-closed environment-variable loading (`reader`, `operator`, `remediator` roles with `>=16`-char non-placeholder tokens), constant-time `hmac.compare_digest` verification, strict payload allowlist validation (`backend` and `port`), per-IP sliding-window rate limiting (`429`), sanitized JSONL audit logging, and Prometheus security metrics (`teras_api_*`).
   - Paired with `security/check_secrets.py` to prevent GitHub PATs, private keys, or `.env` files from entering Git history.

3. **mTLS Reverse Proxy (Nginx / Envoy)**
   - Terminates mutual TLS in front of Flask, issuing client certificates per role.
   - Strong transport identity, but requires managing a local CA, distributing client certs across containers (`teras-hub`, C4 pipeline, C5 remediator), and adds debugging friction in a containerized student lab.

## 3. Decision and Evidence

We chose **Option 2** because it attaches directly to any Flask app in two lines (`security/INTEGRATION.md`), enforces least-privilege separation between readers and writers, feeds attack telemetry straight into C5 Prometheus/Grafana, and requires zero PKI maintenance while staying compatible with an external TLS proxy later.

### Measured Before-vs-After Evidence (`evidence/c6/c6-results.json` & `evidence/c6/security-audit.jsonl`)

Executed against the live Mininet + FRR + VXLAN + C3 `nftables` network (`tests/test_c6.py`):

| Check | Before Protection (`enable_security=False`) | After Protection (`enable_security=True`) |
| :--- | :--- | :--- |
| **Unauthenticated `POST /api/v1/acl` (`port=8081`)** | `200 OK` — attacker hijacked ACL, blocked `door:8080`, opened `door:8081` | `401 Unauthorized` (`missing_token`); `door:8080` remained intact |
| **Forged Bearer Token `POST`** | Not checked (`200`) | `401 Unauthorized` (`invalid_token`); `door:8080` remained intact |
| **Least-Privilege `reader` Token** | N/A | `GET /api/v1/acl` -> `200`; `POST /api/v1/acl` -> `403 Forbidden` |
| **Malformed / Injection Payloads (`99999`, `"static; id"`, `True`)** | Unvalidated / runtime error risk | All 3 rejected with `400 Bad Request` |
| **Authorized `operator` & `remediator` Updates** | N/A | `operator` applied `8081` (`200`, `door:8081` verified); `remediator` restored `8080` (`200`, `cctv:8080` blocked) |
| **Burst Flood (10 rapid requests)** | Unthrottled | `4` requests rejected with `429` + `Retry-After` header |
| **Audit & Secret Hygiene** | No audit trail | `0` raw tokens in `security-audit.jsonl`; `check_secrets.py` caught `2` synthetic leaks and reported `0` findings across the repo |

## 4. Trade-Offs and Cost

- **Transport Confidentiality**: Without a TLS/mTLS proxy, Bearer tokens travel in plaintext if exposed outside localhost or an internal Docker bridge network; for any production or untrusted LAN deployment, place TLS termination in front of Flask.
- **Per-Process State**: The sliding-window rate limiter stores hit timestamps in process memory, which assumes a single Flask API worker (appropriate for Teras Hub's single `teras-hub` container, but would need Redis if horizontally scaled).
