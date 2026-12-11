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

To be completed by the group.

## Deployment

Rebuild instructions will be documented once the
network implementation is complete.

## AI Use

- ChatGPT: Project planning, task allocation,
  documentation and initial repository scaffolding.
- Additional AI-assisted work will be documented
  as development progresses.

All design decisions and experimental results must
be reviewed and verified by the group.
