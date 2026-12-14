# Control-Plane API Security Integration Guide (C4 <-> C6 <-> C5)

This guide defines the shared REST contract and 2-line drop-in integration for Moaid's C4 Flask API (`port 5000`).

## 1. REST Contract

| Method & Path | Required Role | Purpose |
| :--- | :--- | :--- |
| `GET /health` | Public | Liveness probe (`200`) |
| `GET /metrics` | Public (internal Docker network) | Prometheus scrape endpoint for `teras_api_*` security metrics |
| `GET /api/v1/acl?backend=static` | `reader`, `operator`, `remediator` | Read current sensor ACL rules |
| `POST /api/v1/acl` | `operator`, `remediator` | Apply `{"backend": "static" \| "openflow", "port": 8080 \| 8081}` |

## 2. Drop-In Integration into `api/` (2 Lines)

In the C4 Flask application module:

```python
from security.api_guard import init_api_security, require_role, validate_acl_payload

init_api_security(app)  # loads env tokens, enables rate limit, audit log, and /metrics
```

Decorate routes by role and validate JSON payloads:

```python
@app.get("/api/v1/acl")
@require_role("reader", "operator", "remediator")
def get_acl():
    ...

@app.post("/api/v1/acl")
@require_role("operator", "remediator")
def update_acl():
    ok, err, clean = validate_acl_payload(request.get_json(silent=True))
    if not ok:
        app.extensions["teras_security"].validation_failures_total.inc()
        return jsonify({"error": err}), 400
    ...
```

## 3. Environment Variables

Set random `>=16`-character tokens in `.env` (never commit `.env`):
- `TERAS_API_READER_TOKEN`
- `TERAS_API_OPERATOR_TOKEN`
- `TERAS_API_REMEDIATOR_TOKEN`
