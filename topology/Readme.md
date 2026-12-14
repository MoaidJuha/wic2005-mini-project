## Function Descriptions

| Function | Purpose |
|----------|---------|
| `LinuxRouter()` | Creates a Mininet node capable of routing IP packets. |
| `configure_interface()` | Assigns IP addresses to network interfaces. |
| `configure_loopback()` | Configures stable router and VTEP addresses. |
| `build_underlay()` | Creates the three routers and physical links. |
| `configure_underlay()` | Configures IP addressing for the underlay network. |
| `main()` | Starts and manages the network simulation. |
| `CLI(net)` | Opens the Mininet interactive terminal for network testing and monitoring. |
| `net.stop()` | Removes and cleans up the simulated network when finished. |

## VXLAN Function Descriptions

| Function | Responsibility |
|----------|---------------|
| `run_command()` | Executes Linux commands and detects errors during execution. |
| `create_bridge()` | Creates an isolated Linux bridge for a tenant network. |
| `create_vxlan()` | Creates a VXLAN tunnel interface for overlay connectivity. |
| `attach_interface()` | Connects a tenant interface to its corresponding bridge. |
| `build_tenant_hosts()` | Creates seven Mininet hosts representing tenant devices. |
| `configure_vxlan()` | Configures all three tenant VXLAN overlays and their associated network components. |

## ipv6.py Function Descriptions

| Function | Purpose |
|----------|---------|
| `IPV6_ADDRESSES` | Stores the predefined IPv6 addressing scheme used throughout the network. |
| `configure_ipv6()` | Enables IPv6 on network devices and assigns the appropriate IPv6 addresses. |
| `wait_for_ipv6()` | Verifies IPv6 connectivity and ensures the network is ready before testing. |
| `run_command()` | Executes system commands and checks for execution errors. |


## Network Parameters

| Parameter | Value |
|-----------|-------|
| Primary VTEP | `hv1` |
| Secondary VTEP | `hv2` |
| Backup Transit Router | `hv3` |
| VTEP 1 Address | `10.61.255.1` |
| VTEP 2 Address | `10.61.255.2` |
| Primary Interface | `hv1-eth0`, `hv2-eth0` |
| Backup Interfaces | `hv1-eth1`, `hv2-eth1` |
| Routing Protocol | `OSPF Area 0` |
| VXLAN UDP Port | `4789` |
| Tenant A Bridges | `br-a1`, `br-a2` |
| Tenant B Bridges | `br-b1`, `br-b2` |
| Tenant C Bridges | `br-c1`, `br-c2` |
| VXLAN Interfaces | `vxlan100`, `vxlan200`, `vxlan300` |
| Tenant MTU | `1450` |
| IPv4 Allocation | `10.61.0.0/16` |
| IPv6 Allocation | `fd00:1761::/32` |

## Project Structure

```text
teras_topology.py
├── underlay.py
│   ├── Routers
│   ├── Physical Links
│   └── IP Addressing
├── ospf.py
│   ├── Zebra Configuration
│   ├── OSPF Configuration
│   └── Dynamic Routing
└── vxlan.py
    ├── Tenant Hosts
    ├── Tenant Bridges
    └── VXLAN Tunnels
    


