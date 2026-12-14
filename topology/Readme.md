Explanation of the functions
Function	Purpose
LinuxRouter()	Creates a Mininet node capable of routing IP packets
configure_interface()	Assigns IP addresses to network interfaces
configure_loopback()	Configures stable router and VTEP addresses
build_underlay()	Creates the three routers and physical links
configure_underlay()	Configures the IP addressing
main()	Starts and manages the network simulation
CLI(net)	Opens the Mininet interactive terminal
net.stop()	Removes the simulated network when finished