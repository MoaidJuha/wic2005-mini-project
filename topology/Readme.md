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