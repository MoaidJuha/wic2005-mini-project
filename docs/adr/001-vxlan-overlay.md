# ADR 001: Underlay Routing and Tenant Virtualization

**Status:** Accepted  
**Owner:** Muhammad Ikmal Haikal (22001761)  
**Component:** C2 — Underlay and Tenant Networks

## 1. Context

Teras Hub requires a shared network infrastructure supporting three tenants: Software Startup, University Research and Building Systems. Startup and Research use overlapping IPv4 and IPv6 addresses but must remain isolated. The network must also maintain connectivity during link failures and provide a reliable foundation for access control, configuration automation and monitoring.

## 2. Options Considered

### Option 1: Static Routing and VLAN

This approach uses manually configured routes and VLANs to separate tenant networks.

**Advantages**
- Simple configuration for small networks.
- Lower implementation complexity.

**Disadvantages**
- Additional routing configuration is required to support automatic failover.
- Extending tenant Layer 2 networks across a routed infrastructure requires additional mechanisms.
- Less flexible when expanding the network topology.

### Option 2: OSPF and VXLAN

This approach uses dynamic OSPF routing for the underlay and VXLAN overlays for tenant isolation.

**Advantages**
- Automatic route convergence during link failures.
- Supports isolated tenant networks across routed infrastructure.
- Allows overlapping IPv4 and IPv6 addresses in separate VNIs.
- Provides greater flexibility for network expansion.

**Disadvantages**
- Higher configuration and troubleshooting complexity.
- VXLAN encapsulation introduces additional packet overhead.
- Requires routing and overlay connectivity to be established before communication.

## 3. Decision

Option 2 was selected. The underlay consists of three virtual routers configured in a triangular topology using OSPF Area 0. The primary connection has a routing cost of 10, while each backup connection has a cost of 20.

Three VXLAN networks are configured as follows:

| Tenant | VNI | IPv4 subnet | IPv6 subnet |
|---|---:|---|---|
| Startup | 100 | 10.61.10.0/24 | fd00:1761:10::/64 |
| Research | 200 | 10.61.10.0/24 | fd00:1761:10::/64 |
| Building Systems | 300 | 10.61.20.0/24 | fd00:1761:20::/64 |

Separate Linux bridges and VXLAN identifiers isolate tenant traffic, while the redundant OSPF underlay supports automatic routing recovery.

## 4. Evidence

The selected design was evaluated through automated network testing.

| Test | Passed | Failed |
|---|---:|---:|
| Network topology regression | 25 | 0 |
| IPv6 connectivity and isolation | 9 | 0 |
| **Total** | **34** | **0** |

The results confirmed same-tenant connectivity, overlapping address identification, cross-tenant isolation, backup route convergence and primary route recovery.

Supporting evidence:

- `evidence/curveball/c2-regression.txt`
- `evidence/c2/ipv6-test.txt`
- `evidence/c2/failover-results.csv`

## 5. Consequences and Limitations

The selected design provides a resilient dual-stack network that supports overlapping tenant addresses while maintaining isolation. However, it introduces additional routing and encapsulation complexity.

The implementation was evaluated in a virtual Mininet environment. Static routing and VLANs were considered conceptually rather than experimentally benchmarked.

## 6. Future Improvements

The topology could be generated dynamically from validated YAML intent instead of relying on predefined Python configurations. This would improve scalability, maintainability and integration between C1, C2 and C4. Further testing on physical network infrastructure would also help evaluate real-world performance.
