# C6 | Teras Hub Security Analysis & Control-Plane Hardening

## Contents

- `security/threat-model.md` — Structured 10-threat register (Attackers, Mistakes, Leaked Credentials) with blast-radius analysis.
- `security/api_guard.py` — Drop-in Flask middleware implementing fail-closed env token loading, constant-time Bearer RBAC (`reader` / `operator` / `remediator`), allowlist payload validation, sliding-window rate limiting, sanitized JSONL audit logs, and Prometheus metrics.
- `security/c4_api_shim.py` — Reference Flask API wrapping `access-control/acl.py` (`enable_security=True/False` toggle for before-vs-after testing).
- `security/check_secrets.py` — Secret-leak scanner for Git staged files or directory trees.
- `security/INTEGRATION.md` — Integration contract for C4 (`port 5000`) and C5 (`remediator.py` + Grafana).

## Reproduce Before/After Verification

Build and run inside the `teras-hub` container:

```bash
docker compose build
docker compose run --rm teras-hub python3 tests/test_c6.py --output evidence/c6/c6-results.json
```

Run the repository secret scan locally:

```bash
python3 security/check_secrets.py --path .
```
