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