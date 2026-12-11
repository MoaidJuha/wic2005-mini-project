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

RFC 7348 describes VXLAN segmentation over shared
IP infrastructure using independent VNIs.

Reference:
https://www.rfc-editor.org/rfc/rfc7348

The implementation will be validated by:

- Testing connectivity within each tenant.
- Testing isolation between tenants.
- Testing isolation of building systems.
- Testing connectivity after an underlay link failure.

Experimental results will be recorded after testing.

## Trade-offs

VXLAN introduces encapsulation overhead and additional
configuration complexity. MTU settings must account
for encapsulation.

VLANs may be preferable if the network remains within
a simple Layer 2 infrastructure and does not require
overlays across a routed underlay.
