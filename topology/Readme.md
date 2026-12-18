# C2 – Underlay and Tenant Overlays

## 1. Overview

This component implements the network foundation for the Teras Hub 
programmable network mini-project using Mininet, FRRouting, OSPF 
and VXLAN.

The network supports redundant underlay routing, three isolated 
tenant overlays, overlapping IP addresses and dual-stack IPv4 
and IPv6 connectivity.

### Developer Information

- Name: Muhammad Ikmal Haikal
- Student ID: 22001761
- Group: 4
- Course: WIC2005 Programmable Networks
- Role: Architect
- Component: C2 – Underlay and Tenant Overlays

### Objectives

- Build a redundant Mininet underlay network.
- Implement dynamic routing using OSPF.
- Configure three isolated VXLAN tenant overlays.
- Support overlapping IPv4 and IPv6 addresses.
- Provide automatic routing failover.
- Verify tenant connectivity and isolation.
- Provide a network foundation for C1, C3, C4, C5 and C6.

## 2. Technologies Used

| Technology | Purpose |
|---|---|
| Docker Desktop | Reproducible development environment |
| Mininet | Network simulation |
| Python 3 | Automated topology creation |
| FRRouting (FRR) | Dynamic routing |
| OSPFv2 | Underlay routing and failover |
| Linux bridges | Tenant Layer 2 forwarding |
| VXLAN | Tenant network virtualization |
| Open vSwitch | OpenFlow support for C3 integration |
| tcpdump | Packet inspection and isolation testing |

## 3. Network Architecture

### Underlay Topology

                   Primary Path
                   OSPF Cost 10

       hv1 ------------------------- hv2
        |                             |
        | Cost 20             Cost 20 |
        |                             |
        +------------ hv3 -----------+

                   Backup Path
                   Total Cost 40

- hv1: First VXLAN Tunnel Endpoint (VTEP).
- hv2: Second VXLAN Tunnel Endpoint (VTEP).
- hv3: Backup transit router.

During normal operation, OSPF selects the direct connection 
between hv1 and hv2.

If the primary link fails, traffic is automatically rerouted 
through hv3.

### Overlay Topology

       hv1                         hv2
    10.61.255.1                 10.61.255.2

    br-a1 ===== VXLAN 100 ===== br-a2
      |                           |
      a1                          a2

    br-b1 ===== VXLAN 200 ===== br-b2
      |                           |
      b1                          b2

    br-c1 ===== VXLAN 300 ===== br-c2
      |                          |  |
     CCTV                      Door Sensor

Each tenant has an independent Layer 2 forwarding domain.

## 4. IP Address Allocation

The network uses the following allocated address blocks:

- IPv4: 10.61.0.0/16
- IPv6: fd00:1761::/32
- Address block owner: Muhammad Ikmal Haikal (22001761)

### Underlay Interfaces

| Device | Interface | IPv4 Address | OSPF Cost |
|---|---|---|---:|
| hv1 | hv1-eth0 | 10.61.1.1/30 | 10 |
| hv1 | hv1-eth1 | 10.61.1.5/30 | 20 |
| hv2 | hv2-eth0 | 10.61.1.2/30 | 10 |
| hv2 | hv2-eth1 | 10.61.1.9/30 | 20 |
| hv3 | hv3-eth0 | 10.61.1.6/30 | 20 |
| hv3 | hv3-eth1 | 10.61.1.10/30 | 20 |

### Loopback Addresses

| Device | Loopback Address | Function |
|---|---|---|
| hv1 | 10.61.255.1/32 | VTEP and OSPF router ID |
| hv2 | 10.61.255.2/32 | VTEP and OSPF router ID |
| hv3 | 10.61.255.3/32 | OSPF router ID |

Stable loopback addresses allow VXLAN tunnels to remain configured 
when OSPF changes the underlying routing path.

## 5. Tenant Configuration

| Tenant | Description | IPv4 Subnet | IPv6 Subnet | VNI |
|---|---|---|---|---:|
| A | Software start-up | 10.61.10.0/24 | fd00:1761:10::/64 | 100 |
| B | University research | 10.61.10.0/24 | fd00:1761:10::/64 | 200 |
| C | Building systems | 10.61.20.0/24 | fd00:1761:20::/64 | 300 |

Tenants A and B intentionally reuse the same IPv4 and IPv6 
address ranges. Separate VXLAN identifiers prevent address 
conflicts and cross-tenant forwarding.

### Host Configuration

| Host | Tenant | Location | IPv4 Address | IPv6 Address |
|---|---|---|---|---|
| a1 | A | hv1 | 10.61.10.11 | fd00:1761:10::11 |
| a2 | A | hv2 | 10.61.10.12 | fd00:1761:10::12 |
| b1 | B | hv1 | 10.61.10.11 | fd00:1761:10::11 |
| b2 | B | hv2 | 10.61.10.12 | fd00:1761:10::12 |
| cctv | C | hv1 | 10.61.20.11 | fd00:1761:20::11 |
| door | C | hv2 | 10.61.20.12 | fd00:1761:20::12 |
| sensor | C | hv2 | 10.61.20.13 | fd00:1761:20::13 |

### VXLAN Parameters

| Parameter | Value |
|---|---|
| Transport protocol | UDP |
| Destination port | 4789 |
| Underlay MTU | 1500 bytes |
| Tenant MTU | 1450 bytes |
| VTEP 1 | 10.61.255.1 |
| VTEP 2 | 10.61.255.2 |
| Underlay routing protocol | OSPFv2 Area 0 |

## 6. File Structure

| File | Description |
|---|---|
| `__init__.py` | Defines the topology Python package |
| `underlay.py` | Creates routers, physical links and IPv4 addressing |
| `ospf.py` | Starts FRRouting daemons and configures OSPF |
| `vxlan.py` | Creates tenant hosts, Linux bridges and VXLAN tunnels |
| `ipv6.py` | Configures tenant IPv6 addresses and readiness checks |
| `teras_topology.py` | Main entry point integrating all C2 components |

### Related Files

- `../configs/frr/` – FRRouting configuration files.
- `../tests/test_c2.py` – Automated C2 validation.
- `../tests/test_failover.py` – Failover performance measurements.
- `../tests/test_ipv6.py` – IPv6 validation.
- `../tests/test_c3.py` – C2 and C3 integration testing.

## 7. Installation and Execution

Run the following commands from the root of the repository.

### Start the Docker Environment

```bash
docker compose up -d --build
```

### Enter the Docker Container

```bash
docker compose exec teras-hub bash
```

### Start the Network

Inside the Docker container:

```bash
cd /workspace

python3 -m topology.teras_topology
```

The program automatically creates the network, configures 
routing and overlays, verifies network readiness, and starts 
the Mininet CLI.

## 8. Manual Network Verification

Execute the following commands inside the Mininet CLI.

### Display Network Topology

```bash
nodes
net
```

### Verify OSPF Neighbours

```bash
hv1 vtysh --pathspace=hv1 -c "show ip ospf neighbor"
hv2 vtysh --pathspace=hv2 -c "show ip ospf neighbor"
hv3 vtysh --pathspace=hv3 -c "show ip ospf neighbor"
```

### Verify Routing Tables

```bash
hv1 vtysh --pathspace=hv1 -c "show ip route ospf"
```

### Verify VXLAN Interfaces

```bash
hv1 ip -d link show type vxlan
hv2 ip -d link show type vxlan
```

### Verify Same-Tenant Connectivity

```bash
a1 ping -c 4 10.61.10.12
b1 ping -c 4 10.61.10.12
cctv ping -c 4 10.61.20.12
```

### Verify IPv6 Connectivity

```bash
a1 ping -6 -c 4 fd00:1761:10::12
b1 ping -6 -c 4 fd00:1761:10::12
cctv ping -6 -c 4 fd00:1761:20::12
```

### Verify Overlapping IP Endpoint Identity

```bash
a1 ip neigh show
b1 ip neigh show
```

The destination address 10.61.10.12 should resolve to different 
MAC addresses in Tenant A and Tenant B.

### Verify Building System Isolation

```bash
a1 ping -c 3 -W 1 10.61.20.13
b1 ping -c 3 -W 1 10.61.20.13
```

Both probes should fail because inter-tenant routing is not enabled.

## 9. Automatic Failover Demonstration

### Check the Primary Route

```bash
hv1 ip route get 10.61.255.2
```

Expected next hop:

    10.61.1.2 via hv1-eth0

### Disable the Primary Link

```bash
link hv1 hv2 down
```

After OSPF converges, check the route again:

```bash
hv1 ip route get 10.61.255.2
```

Expected backup next hop:

    10.61.1.6 via hv1-eth1

### Verify Overlay Connectivity

```bash
a1 ping -c 4 10.61.10.12
b1 ping -c 4 10.61.10.12
cctv ping -c 4 10.61.20.12
```

### Restore the Primary Link

```bash
link hv1 hv2 up
```

OSPF should return to the preferred primary path after convergence.

## 10. Automated Testing

Run the following commands inside the Docker container, 
from /workspace, with no other Mininet simulation running.

### C2 Functional Tests

```bash
python3 -u -m topology.teras_topology --test
```

### IPv6 Validation

```bash
python3 -u -m topology.teras_topology --ipv6-test
```

### Failover Performance Tests

```bash
python3 -u -m topology.teras_topology \
    --failover-test --trials 5
```

### Save Test Evidence

```bash
mkdir -p evidence/c2
set -o pipefail

python3 -u -m topology.teras_topology --test \
    2>&1 | tee evidence/c2/automated-c2-test.txt
```

## 11. Integration with C3 – Access Control

The C2 topology provides the network foundation for the C3 
static ACL and OpenFlow ACL implementations.

C3 dynamically inserts an access-control edge between 
the building tenant bridge and the sensor.

    br-c2 @ hv2
         |
      c3-peer
         |
       c3-up
         |
      c3-sensor
    (ACL enforcement)
         |
     hv2-sensor
         |
       Sensor

The static ACL uses nftables inside the sensor namespace, 
while the OpenFlow ACL uses an Open vSwitch userspace switch.

C3 reuses the existing C2 topology without replacing the 
six Linux tenant bridges.

### Run the Integrated C2+C3 Test

```bash
mkdir -p evidence/c3

python3 -u tests/test_c3.py \
    --samples 12 \
    --output evidence/c3/comparison-results.json
```

### Verified Integration Results

The full C3 comparison completed successfully with exit code 0.

| Measurement | Static ACL | OpenFlow ACL |
|---|---:|---:|
| Policy checks passed | 20/20 | 20/20 |
| IPv4 median connection time | 0.3225 ms | 0.5830 ms |
| IPv6 median connection time | 0.1735 ms | 0.3990 ms |
| Median policy update and verification | 63.3095 ms | 53.2270 ms |

These results demonstrate compatibility between the C2 network 
foundation and both C3 ACL implementations.

Failover testing while C3 enforcement is active remains a 
separate integrated regression test.

## 12. Implementation Status

- [x] Triangular Mininet underlay
- [x] IPv4 addressing
- [x] FRRouting and OSPF
- [x] Primary and backup routing paths
- [x] Automatic routing failover
- [x] VXLAN VNI 100
- [x] VXLAN VNI 200
- [x] VXLAN VNI 300
- [x] Overlapping IPv4 addresses
- [x] Dual-stack tenant addressing
- [x] Tenant isolation
- [x] Building system isolation
- [x] Automated C2 testing
- [x] Failover performance measurement
- [x] C3 functional integration
- [ ] Combined C2+C3 failover regression testing

## 13. Known Limitations

- The network runs in a simulated Mininet environment.
- Docker Desktop requires privileged container permissions 
  for network simulation.
- Open vSwitch operates using the userspace datapath due to 
  the observed WSL2 kernel module compatibility issue.
- OSPF convergence may temporarily interrupt connectivity.
- VXLAN introduces additional encapsulation overhead.
- VXLAN provides isolation but does not provide encryption 
  or authentication by itself.
- Docker resource-limit and traffic-shaping warnings may 
  influence performance measurements.

## 14. Documentation and Evidence

- [Network integration contract](../docs/network-contract.md)
- [C2 Architecture Decision Record](../docs/adr/001-c2-underlay-overlay.md)
- [C2 testing evidence](../evidence/c2/)
- [C3 integration evidence](../evidence/c3/)

## 15. AI Usage Declaration

ChatGPT by OpenAI was used to assist with network architecture 
planning, Docker configuration, Python development, OSPF and 
VXLAN configuration, troubleshooting, automated testing and 
technical documentation.

The generated suggestions were reviewed and tested in the 
actual development environment. All reported experimental 
results were obtained from executed tests.