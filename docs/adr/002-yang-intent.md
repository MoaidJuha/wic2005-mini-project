# ADR 002: YANG for Intent Validation

Status: Proposed

## Decision Context

Network configuration must be validated before
changes are applied to Teras Hub's infrastructure.

## Options Considered

1. Custom Python validation using manually written
   validation functions.

2. YANG-based schema validation using yanglint.

## Proposed Decision

Use a YANG model to define the permitted network
configuration.

The pipeline will read intent.yaml, convert it into
YANG-compatible JSON and validate it against
network.yang before proceeding.

Custom Python checks may supplement schema validation
where additional operational checks are necessary.

## Evidence and Validation

YANG provides a structured approach to defining
configuration data, constraints and permitted values.

Reference:
https://www.rfc-editor.org/rfc/rfc7950

The implementation will be validated by:

- Accepting valid network configurations.
- Rejecting invalid VNI values.
- Rejecting missing required fields.
- Rejecting configurations that violate schema constraints.
- Confirming invalid intent never reaches the API.

Experimental results will be recorded after testing.

## Trade-offs

YANG introduces additional modelling and validation
complexity, but provides a reusable configuration schema.

Custom Python validation may be simpler for small,
specialised checks, but cannot replace the YANG
requirement in this assignment.
