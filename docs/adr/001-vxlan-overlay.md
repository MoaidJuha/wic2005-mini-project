# ADR 001: VXLAN for Tenant Isolation

Status: Proposed

## Decision Context

Teras Hub requires three isolated tenant networks.
The Startup and Research tenants use overlapping IPv4
addresses. Building systems must not be accessible
to either tenant.

## Options Considered

1. VLANs (IEEE 802.1Q): Layer 2 segmentation using
   12-bit VLAN identifiers.

2. VXLAN: Layer 2 overlays over an IP underlay using
   24-bit VXLAN network identifiers.

## Proposed Decision

Use VXLAN with the following tenant assignments:

- Startup: VNI 100
- Research: VNI 200
- Building: VNI 300

## Evidence and Validation

The architecture was evaluated through automated connectivity, endpoint identity, packet leakage, routing failover, and tenant isolation tests.

### Initial Automated C2 Test Results

| Measurement | Observed Result |
|-------------|----------------|
| Total Automated Tests | 25 |
| Passed | 21 |
| Failed | 4 |
| Initial Pass Rate | 84% |

The four failures occurred during the initial cross-hypervisor connectivity tests. Subsequent connectivity, endpoint identity, and failover tests completed successfully.

These results indicated that OSPF route convergence and VXLAN tunnel establishment were not fully completed when the initial test sequence began.

To improve reliability, readiness verification procedures were introduced to confirm:

- Loopback reachability between VTEPs
- Primary route selection
- Tenant-to-tenant connectivity

before any automated validation tests were executed.

The final post-fix results should be obtained from the latest automated test log.

---

## Endpoint Identity Verification

Tenant A and Tenant B successfully resolved the same destination IPv4 address (`10.61.10.12`) to different MAC addresses.

| Tenant | Destination IP | Observed MAC Address |
|---------|---------------|---------------------|
| A | `10.61.10.12` | `02:00:00:01:00:12` |
| B | `10.61.10.12` | `02:00:00:02:00:12` |

This confirms that overlapping IPv4 address spaces can coexist within separate tenant forwarding domains.

Additional packet captures performed on Tenant B's destination host detected no matching Tenant A ICMP traffic during testing, demonstrating effective tenant isolation.

---

## Underlay Failover Validation

During normal operation, the preferred route to the remote VTEP used the direct primary path.

### Primary Path

| Parameter | Value |
|------------|---------|
| Next Hop | `10.61.1.2` |
| Interface | `hv1-eth0` |

After disabling the primary connection, OSPF selected the backup path.

### Backup Path

| Parameter | Value |
|------------|---------|
| Next Hop | `10.61.1.6` |
| Interface | `hv1-eth1` |

Tenant communication remained operational after routing convergence.

When the primary connection was restored, traffic automatically reverted to the preferred direct route according to the configured OSPF costs.

---

## Failover Performance Results

Repeated failover trials were performed to evaluate OSPF convergence and VXLAN overlay recovery during primary link failures.

| Metric | Result |
|---------|---------|
| Total Trials | 5 |
| Successful Trials | 5 |
| Average Routing Convergence | 0.3121 s |
| Average Overlay Recovery | 1.0540 s |
| Minimum Overlay Recovery | 0.3190 s |
| Maximum Overlay Recovery | 3.9928 s |

All failover trials completed successfully, resulting in a 100% success rate. The average OSPF routing convergence time was approximately 0.31 seconds, while the average overlay recovery time was 1.05 seconds.

Although recovery times varied across trials, tenant connectivity was restored in every case. The maximum observed recovery time of 3.99 seconds indicates the worst-case convergence scenario during testing, while the minimum recovery time of 0.32 seconds demonstrates the best observed failover performance.

---


The final measured values should be obtained from:

```text
evidence/c2/failover-results.csv

## Trade-offs

VXLAN introduces encapsulation overhead and additional
configuration complexity. MTU settings must account
for encapsulation.

VLANs may be preferable if the network remains within
a simple Layer 2 infrastructure and does not require
overlays across a routed underlay.
