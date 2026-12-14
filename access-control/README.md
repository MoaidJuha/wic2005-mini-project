# C3 | Building sensor access control

Both modes protect the existing C2 `sensor` link at `hv2`. A two-port bridge connects `br-c2` to the sensor. `door` represents the permitted client, and `cctv` exercises the blocked path from the same building VXLAN. The fixture listens on TCP 8080 and 8081. The active policy allows just one of those ports for `door`, matching the two endpoint IPs and the TCP port in each direction. Both modes allow ARP and IPv6 neighbor solicitations and advertisements. The tenant VXLANs remain in place.

| Mode | Implementation |
|---|---|
| Static | Linux bridge and stateless nftables IP rules on the sensor interface |
| OpenFlow | OVS userspace bridge with OpenFlow 1.4 match/action rules, a drop table miss and atomic flow updates |

## Reproduce

Use the C2 Mininet environment with its topology modules, FRR configurations, OVS, curl, nftables and ethtool. After C2 and C3 are in the same checkout, run this from the repository root using the C2 Compose stack:

```sh
docker compose build
docker compose run --rm --entrypoint /bin/bash teras-hub -lc '
  apt-get update && apt-get install -y --no-install-recommends nftables ethtool &&
  tr -d "\r" < entrypoint.sh > /tmp/teras-entrypoint.sh &&
  bash /tmp/teras-entrypoint.sh python3 tests/test_c3.py --output /tmp/c3-results.json &&
  cat /tmp/c3-results.json
'
```

Set `--output` to a file in the mounted workspace to retain a new copy. The test starts fresh C2 namespaces, verifies both ports listen before adding the ACL edge, then runs static → OpenFlow → OpenFlow → static. Each round uses identical endpoints and tests both IP families. Six cases per mode round exercise the ACL itself. Four more exercise the separate A/B-to-building VXLAN boundary. It records TCP connect times after warm-up and verifies policy changes in live rules and traffic. Update times include reading installed rules and a successful TCP/HTTP probe in both families. The test checks the previous port is blocked after each update.

## Pipeline handoff

The network launcher can add the edge with `attach_sensor_edge(hv2, sensor)` and `edge_mode(backend, port, sensor.pid)` from [acl.py](acl.py), after C2 underlay and VXLAN setup. Keep both contexts open for the lifetime of the lab. The active mode owns the dedicated edge bridge. The launcher selects the backend at startup. Both modes use the same veth checksum settings. A packet capture during setup showed an invalid TCP checksum after userspace OVS forwarded an offloaded frame, so transmit checksum offload is disabled at both ingress peers for this lab edge.

The API adapter can operate the running backend using the same script:

```sh
python3 access-control/acl.py read static --sensor-pid "$SENSOR_PID"
python3 access-control/acl.py apply static --sensor-pid "$SENSOR_PID" --port 8081
```

The API should get the live PID from the Mininet sensor object. The OpenFlow backend uses `openflow` without a PID. These commands are local adapter entry points. In the combined project, C4 owns validation, planning, API access, serialization, zero-write re-runs, drift detection and post-change verification. Rule readback includes live counters and durations. Normalize those fields when comparing configuration.

The policy is stateless and trusts the isolated lab's endpoint IP assignments. Static mode drops disallowed IP traffic as it reaches the sensor's network stack. OpenFlow drops it on the upstream switch. The measurements characterize these two implementations on this emulated edge.

[Decision record](../docs/adr/003-sensor-acl.md) · [OVS matching fields](https://www.openvswitch.org/support/dist-docs/ovs-fields.7.html)

## Experiment record

[Raw JSON](../tests/c3-results.json) records all 40 access checks, TCP connect times, rule update times, and final rule counters. Both modes passed. See the decision record for the comparison and recommendation.

## AI use

OpenAI Codex helped implement the C3 backends, write and run the comparison, diagnose the Docker/WSL networking issues, and draft this documentation and the C3 decision record. Measurements are captured from the running C2 Mininet topology.
