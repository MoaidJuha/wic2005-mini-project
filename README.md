# Teras Hub | WIC2005 Programmable Networks

[Mini-project brief](https://firdaussahran.github.io/wic2005/mini-project/) · Semester I 2026/2027

Teras Hub is a co-working building in Cyberjaya. Two tenants use the same IP addresses, and neither may reach the building's CCTV, door access or sensors. This lab demonstrates tenant isolation, a backup route and a review process for changing access to the building sensor.

## Rebuild the lab

Use Docker with Linux containers and Docker Compose v2 on an isolated lab machine. Mininet needs a privileged container. Compose publishes the management and monitoring ports on the host, and the API uses plain HTTP. Keep these ports off untrusted networks.

From a Bash shell at the repository root, create `.env` once. Skip this step if you already have a configured file.

```sh
cp -n .env.example .env
```

Set `GRAFANA_ADMIN_PASSWORD` and give `TERAS_API_READER_TOKEN`, `TERAS_API_OPERATOR_TOKEN` and `TERAS_API_REMEDIATOR_TOKEN` distinct random values of at least 16 characters each. Keep `.env` out of Git. Leave the remaining settings at their defaults for the tests below.

```sh
docker compose config --quiet
docker compose up -d --build
docker compose ps
docker compose logs --tail=50 teras-hub
```

Wait for `Teras Hub C2+C3 live lab ready` and the API on port 5000. Check that the pipeline can read the initial policy.

```sh
docker compose exec teras-hub python3 pipeline/sync.py intent/intent.yaml --plan-only
```

On a fresh lab, expect `CHECK: ok`, the static policy on TCP 8080 and `PLAN: no changes needed (idempotent)`. Open [Grafana](http://localhost:3000) with the credentials from `.env`. Check [Prometheus targets](http://localhost:9090/targets) if the dashboard is empty.

Run `docker compose down` to stop and remove the containers. Rebuilding starts a new configuration history. Generate fresh plans after each rebuild.

## Network and address ownership

The group uses **Ikmal's address block** because he has the lowest student ID. The IPv4 block is `10.61.0.0/16` and the IPv6 block is `fd00:1761::/32`.

| Tenant | Hosts | IPv4 subnet | VXLAN VNI |
| --- | --- | --- | ---: |
| Software startup | `a1`, `a2` | `10.61.10.0/24` | 100 |
| University research | `b1`, `b2` | `10.61.10.0/24` | 200 |
| Building systems | `door`, `cctv`, `sensor` | `10.61.20.0/24` | 300 |

Mininet connects `hv1`, `hv2` and `hv3` over a redundant underlay. FRRouting runs OSPF so traffic can take an alternate path after a link failure. Separate VXLAN identifiers keep the overlapping subnets isolated. Within the building network, only `door` may connect to the sensor service.

All five [failover trials](evidence/c2/failover-results.csv) passed. Routing converged in about 0.31 seconds, but overlay recovery took 3.99 seconds in the first trial and about 0.32 seconds in the other four.

## Responsibilities, decisions and evidence

| Part | Owner | Architecture decision | Test evidence |
| --- | --- | --- | --- |
| C1 | Moaid | [Validate intent with YANG](docs/adr/002-yang-intent.md) | [Invalid intent](evidence/c4/bad-intent.txt) |
| C2 | Ikmal (leader) | [Underlay and VXLAN isolation](docs/adr/001-vxlan-overlay.md) | [Tenant tests](evidence/c2/automated-c2-test.txt), [IPv6](evidence/c2/ipv6-test.txt) |
| C3 | Liu Chenze | [Static and OpenFlow sensor access control](docs/adr/003-sensor-acl.md) | [Measurements](tests/c3-results.json) |
| C4 | Moaid | [Change pipeline and concurrency](docs/adr/004-pipeline-and-concurrency.md) | [Idempotence](evidence/c4/live-idempotence.txt), [drift](evidence/c4/drift.txt) |
| C5 | Fan Chenhao | [Monitoring and automatic recovery](docs/adr/005-monitoring-remediation.md) | [Recovery tests](evidence/c5/c5-results-final.txt) |
| C6 | Fan Chenhao | [API security controls](docs/adr/006-security-controls.md) | [Security tests](evidence/c6/c6-results.txt) |

## Why the lab uses static access control

Both implementations passed all 20 policy checks per mode. The [comparison](access-control/README.md) used 24 samples per metric per mode across two runs with reversed execution order.

| Median time | Static nftables | OpenFlow |
| --- | ---: | ---: |
| IPv4 TCP connection | 0.140 ms | 0.334 ms |
| IPv6 TCP connection | 0.152 ms | 0.333 ms |
| Apply, read back and verify both address families | 85.328 ms | 43.660 ms |

Static rules had lower connection times and require fewer components for one sensor policy. OpenFlow updated the policy faster and filters traffic one hop earlier. Frequent changes would make OpenFlow worth reconsidering. These measurements include the different bridge stacks and enforcement locations.

## Change the sensor policy

The [lab runner](monitoring/lab_runner.py) builds the topology at startup. The [pipeline](pipeline/sync.py) validates the full [intent](intent/intent.yaml) against the [YANG model](intent/network.yang) with `yanglint` and manages the live sensor ACL through the [API](api/app.py).

1. Check the intent and save the proposed changes against the current configuration version.

   ```sh
   docker compose exec teras-hub python3 pipeline/sync.py intent/intent.yaml --save-plan /tmp/approved-plan.json
   docker compose exec teras-hub cat /tmp/approved-plan.json
   ```

2. Review the version, intent and proposed changes. If approved, apply the saved plan and check the verification output.

   ```sh
   docker compose exec teras-hub python3 pipeline/sync.py intent/intent.yaml --apply-plan /tmp/approved-plan.json
   docker compose exec teras-hub python3 pipeline/sync.py intent/intent.yaml --plan-only
   ```

   With the default intent on a fresh lab, expect `NO-OP: approved network state already satisfied`. A successful change prints `VERIFY: ok`. The second command should show no pending changes. If the plan is stale, review a newly generated plan.

3. Test validation with an incorrect building VNI. This command should exit with an `INVALID` message before contacting the API.

   ```sh
   docker compose exec teras-hub python3 pipeline/sync.py tests/fixtures/bad-intent.yaml --plan-only
   ```

## Curveball — concurrent approvals

Two contractors reviewed plans at version 2. A changed the port to 8081. B had approved a plan with no changes, yet the old pipeline recalculated B's plan and silently restored 8080. The [API history](evidence/curveball/approval-problem-history.json) shows both writes succeeded.

Locking each API request left a gap between review and application. The team chose [version-bound plans over exclusive reservations](docs/adr/adr-curveball-approved-plans.md) so contractors can plan independently. A stale approval now requires a new review.

Start with a compliant static policy on 8080. Run these tests one at a time in the isolated lab. Each temporarily switches to 8081 and restores 8080 on success.

```sh
docker compose exec teras-hub python3 tests/test_curveball_pipeline.py
docker compose exec teras-hub python3 tests/test_curveball_live.py
```

The pipeline test checks that an unapproved change fails, A's approved change passes verification, and B's [stale plan is rejected](evidence/curveball/fixed-contractor-b-rejected.txt) while 8081 remains active. A fresh approval restores 8080. The live test exercises concurrent API requests and replay of an outdated approval.

Compare the [original failure](evidence/curveball/regression-before-fix.txt), [fixed pipeline run](evidence/curveball/regression-after-fix.txt) and [integration regression](evidence/curveball/full-integration-regression.txt).

## Monitoring and security

Grafana displays OSPF neighbor counts, sensor connection latency and ACL compliance. Prometheus detects persistent drift and [Alertmanager](http://localhost:9093) triggers the remediator. It rechecks the sensor policy before requesting a repair through the API. The default cooldown is 35 seconds, with at most two repair attempts in 300 seconds.

The [threat model](security/threat-model.md) covers unauthorized changes and credential exposure. The API separates reader, operator and remediator permissions, validates requests, limits bursts and records [audit events](evidence/c6/security-audit.jsonl). The security tests show that a missing token returns HTTP 401 and a reader attempting a write receives HTTP 403.

## Working agreement

- **Meetings** — [Add the day, time, frequency and meeting location or platform.]
- **Disagreements** — [Describe how the group compares options and makes a final decision if members disagree.]

## AI use

- **OpenAI ChatGPT** assisted with network design, Docker setup, Python development, OSPF and VXLAN configuration, troubleshooting, automated tests and documentation, as recorded in the [topology notes](topology/Readme.md#15-ai-usage-declaration).
