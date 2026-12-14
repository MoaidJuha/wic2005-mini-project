# ADR 003 | Sensor access control at the building edge (C3)

## Context

Teras Hub needs one service reachable from the approved building client and denied to other clients. C2 places the sensor behind `hv2` on VNI 300. The two ACL options can cover the same service link and leave the existing tenant overlays in place.

## Options

1. **Static ACL.** Bridge the link with Linux and enforce a scoped nftables IP ruleset in the sensor namespace. The Docker WSL kernel supported the `inet` family and rejected a `bridge` table.
2. **Programmable ACL.** Bridge the same link with OVS and install OpenFlow match/action rules with a default drop.

## Recommendation and evidence

Recommend **static nftables** for the current sensor policy. Both implementations passed all 20 access checks per mode (12 ACL checks and 8 tenant-isolation checks). Static had lower median TCP connection times and needs fewer moving parts for a small policy. OpenFlow applied and verified the port change faster. Reconsider OpenFlow if the deployment needs frequent updates or enforcement at the switch before traffic reaches the sensor.

| Metric | Static median / p95 | OpenFlow median / p95 |
|---|---:|---:|
| IPv4 TCP connect | 0.140 / 0.202 ms | 0.334 / 0.413 ms |
| IPv6 TCP connect | 0.152 / 0.229 ms | 0.333 / 0.478 ms |
| Apply, read back and verify both families | 85.328 / 140.748 ms | 43.660 / 53.582 ms |

Each metric has 24 samples per mode from two runs with reversed mode order, on the same Mininet deployment of C2 commit `6b3085d`. Update probes used the local adapter. The lab kernel reported missing traffic-control queue types when setting up C2. The allowed connection samples used the local building edge.

[Raw samples and rule counters](../../tests/c3-results.json) · [Reproduction instructions](../../access-control/README.md)

## Trade-offs

Static rules offer packet counters at the sensor's network stack. OpenFlow filters one hop earlier and offers explicit forwarding actions and flow-table inspection. It adds OVS and the management of its ports and flows. The comparison includes both bridge stacks and enforcement locations. The stateless policy assumes the isolated lab's endpoint IP assignments.
