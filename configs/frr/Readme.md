## OSPF Configuration Explanation

| Configuration | Purpose |
|--------------|---------|
| `ip ospf cost 10` | Assigns a lower OSPF cost to the primary link, making it the preferred path. |
| `ip ospf cost 20` | Assigns a higher OSPF cost to backup links, causing them to be used only when the primary path is unavailable. |
| `ip ospf network point-to-point` | Configures the interface as an OSPF point-to-point network, optimizing neighbor discovery and route advertisements. |
| `router ospf` | Enables the OSPF routing process on the router. |
| `ospf router-id` | Assigns a unique identifier to the OSPF router. |
| `network ... area 0` | Enables OSPF on interfaces matching the specified network and places them in Area 0. |
| `passive-interface lo` | Advertises the loopback interface in OSPF while preventing OSPF Hello packets from being sent on it. |