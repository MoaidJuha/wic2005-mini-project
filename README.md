# Teras Hub — Programmable Networks Mini-Project

## Group Members & Responsibilities

| Member | Components | Responsibility |
|--------|------------|----------------|
| Ikmal (Leader) | C2 | Underlay & Tenants |
| Moaid | C1 + C4 | Intent, YANG & Automation Pipeline |
| Liu Chenze | C3 | One Job, Two Ways |
| Fan Chenhao | C5 + C6 | Monitoring & Security |

## Address Block

In accordance with the assignment brief, the address
block belongs to the member with the lowest student ID.

- Member: Ikmal
- IPv4: `10.61.0.0/16`
- IPv6: `fd00:1761::/32`

## Tenant Networks

| Tenant | IPv4 Subnet | VNI |
|--------|-------------|-----|
| Software Startup | 10.61.10.0/24 | 100 |
| University Research | 10.61.10.0/24 | 200 |
| Building Systems | 10.61.20.0/24 | 300 |

The Startup and Research tenants intentionally use
overlapping IP addresses and must remain isolated.
Building systems must be inaccessible to other tenants.

## Project Architecture & Tool Stack

- Underlay: Mininet with a redundant network path
- Overlay: VXLAN
- Hosts: hv1, hv2, hv3
- Intent model: YANG (network.yang)
- Intent configuration: YAML (intent.yaml)
- Validation: yanglint with YANG-compatible JSON
- Pipeline: Python (sync.py)
- API: Flask REST API, port 5000
- Access control: Static ACLs and OpenFlow
- Monitoring: Prometheus and Grafana
- Version control: Git

## Automation Pipeline

Check → Plan → Apply → Verify

The pipeline must reject invalid intent, detect
configuration drift and support idempotent execution.

## Repository Structure

- docs/adr/        - Architecture decision records
- docs/diagrams/   - Architecture diagrams
- intent/          - YANG models and intent files
- pipeline/        - Network automation pipeline
- topology/        - Network topology and VXLAN overlays
- api/             - Network configuration API
- access-control/  - Static and OpenFlow implementations
- monitoring/      - Telemetry and automated remediation
- security/        - Security analysis and protections
- tests/           - Tests and experimental evidence

## Working Agreement

- **Communication:** WhatsApp group chat for day-to-day coordination; ad-hoc Discord calls when we need to debug together.
- **Meetings:** No fixed schedule — we agree a time in the group chat when a joint session is needed.
- **Disagreements:** Majority vote. If tied, the group leader (Ikmal) decides; the dissenting view is recorded in the relevant ADR.
- **Git:** One shared repo, each member owns their own areas (C1+C4, C2, C3, C5+C6). Everyone commits in small steps with clear messages. No one pushes all at once at the end.

## AI use

Level 3 (Open). AI tools were used, declared per the brief:

- **Claude (Anthropic)** helped scaffold the C4 API and pipeline, draft tests, and write documentation. All code was reviewed, tested against our own network, and every member can explain their own section.
- **OpenAI ChatGPT** assisted with network design, Docker setup, Python development, OSPF and VXLAN configuration, troubleshooting, automated tests and documentation.
- Other members used AI for research and drafting in their own sections; each owns and defends their part.

All measurements, logs and evidence files come from our own runs. No results were fabricated.

## Rebuild instructions

One command rebuilds the whole network from scratch on a fresh Docker host:

~~~bash
cd ~/wic2005-mini-project
cp .env.example .env            # then edit .env with your own random tokens
docker compose up --build -d
~~~

Then run the test suites:

~~~bash
pytest tests/ -v
~~~

### Environment setup

Copy `.env.example` to `.env` and fill in:

- `TERAS_API_READER_TOKEN`, `TERAS_API_OPERATOR_TOKEN`, `TERAS_API_REMEDIATOR_TOKEN` — random strings ≥16 chars (e.g. `openssl rand -hex 16`).
- `GRAFANA_ADMIN_PASSWORD` — a local-only password.
- The rest of the defaults are fine for the lab.

Never commit `.env` — it is in `.gitignore`.

## C1–C6 System Integration

The Teras Hub system integrates six components into a
programmable network with automated configuration, monitoring,
access control and secure remediation.

| Component | Function |
|-----------|----------|
| C1 | Network intent and YANG validation |
| C2 | Mininet topology, OSPF, VXLAN and IPv6 |
| C3 | Static and OpenFlow access control |
| C4 | Configuration validation, planning, application and verification |
| C5 | Monitoring, drift detection and closed-loop remediation |
| C6 | API authentication, authorization and security auditing |

### Integration Workflow

1. C1 defines and validates the desired network intent.
2. C4 compares the desired ACL configuration with the current state.
3. C6 authenticates and authorizes configuration requests.
4. C3 applies the ACL policy to the live C2 network.
5. C4 verifies the actual network configuration.
6. C5 monitors network health and detects configuration drift.
7. C5 restores the approved ACL policy through the secured API.

### Current Implementation Scope

The configuration pipeline manages live ACL policies.
The underlying topology is constructed using the C2 topology
modules. Static ACL is used for the integrated monitoring and
remediation system, while OpenFlow is evaluated separately in C3.

### Deployment

Start the integrated system:

    docker compose up -d --build

Check container status:

    docker compose ps

Stop the system:

    docker compose down

### Configuration Approval Workflow
# Generate a configuration plan
python3 pipeline/sync.py intent/intent.yaml \
    --save-plan /tmp/approved-plan.json

# Review the plan
cat /tmp/approved-plan.json

# Apply the reviewed plan
python3 pipeline/sync.py intent/intent.yaml \
    --apply-plan /tmp/approved-plan.json

### Testing Evidence

Integration and regression test results are stored in:

- evidence/c2/
- evidence/c3/
- evidence/c4/
- evidence/c5/
- evidence/c6/
- evidence/integration/

## Curveball: Concurrent Configuration Approvals

The original configuration pipeline could silently replace
a previously reviewed plan with a newly calculated plan.

The solution introduces version-bound approved plans.
Each plan records the expected configuration version,
requested intent and proposed changes.

The pipeline rejects outdated plans and requires operators
to generate and review a fresh plan before applying changes.

### Curveball Regression Testing

Run against the live integrated network:

    python3 tests/test_curveball_live.py
    python3 tests/test_curveball_pipeline.py

### Evidence

Before-and-after test results, API history and integration
regression results are available in evidence/curveball/.

The design decision and alternative solutions are documented
in docs/adr/adr-curveball-approved-plans.md.

