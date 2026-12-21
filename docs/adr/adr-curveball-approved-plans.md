# ADR: Preventing Lost Configuration Approvals

## Status

Accepted

## Context

Two contractors prepared conflicting ACL plans using the same
starting configuration version.

The original pipeline retrieved the latest network state every
time a configuration was applied. Therefore, a previously
reviewed plan could be replaced by a newly calculated plan
without requiring another approval.

## Evidence

Both contractors prepared plans at configuration version 2.

Contractor A successfully changed the permitted ACL port from
8080 to 8081, increasing the configuration version to 3.

Contractor B's original plan required no changes. However,
executing the original intent again caused the pipeline to
calculate and apply a different plan, restoring port 8080
and increasing the configuration version to 4.

Both operations reported success.

## Root Cause

The pipeline did not bind the approved configuration plan to
the state version observed during planning.

API locking protected individual requests, but did not protect
the approval workflow across separate pipeline executions.

## Options Considered

### Option 1: Exclusive Maintenance Reservation

Reserve the configuration state from planning until approval
and application are completed.

Advantages:

- Prevents other contractors from changing the configuration
  while a plan is awaiting approval.
- Simplifies configuration coordination.

Disadvantages:

- Other contractors must wait.
- Delayed approvals can block maintenance activities.
- Requires reservation expiry and recovery mechanisms.

### Option 2: Version-Bound Approved Plans

Save the approved intent, proposed changes and expected
configuration version.

Reject the plan if the network state has changed before
application.

Advantages:

- Supports independent concurrent planning.
- Prevents outdated plans from being silently recalculated.
- Makes conflicting approvals visible.
- Reuses the existing API version checking and state locking.

Disadvantages:

- Rejected plans must be regenerated and reviewed.
- Requires additional plan validation and storage.

## Decision

Select Option 2: Version-Bound Approved Plans.

The pipeline must save a plan before applying a configuration
change. During application, the saved plan is compared with
the current network state.

An outdated or mismatched plan is rejected.

The existing API locking, version checking and live ACL
verification remain enabled.

## Verification

After implementing the fix:

- Both contractors prepared plans at version 4.
- Contractor A successfully applied port 8081 at version 5.
- Contractor B's outdated version 4 plan was rejected.
- The live network remained compliant on port 8081.
- Contractor B generated a fresh version 5 plan.
- The fresh plan restored port 8080 at version 6.

## Limitations

Operator approval is represented by reviewing and applying
a saved plan file. Cryptographically signed approvals and
formal multi-user approval identities are not implemented.

Plans must be regenerated after a complete laboratory reset.

## Reflection

The original design protected individual configuration
requests but did not preserve consistency between planning,
approval and application.

The updated design introduces version-bound plans, mandatory
plan validation and explicit conflict rejection to prevent
silent replacement of previously approved changes.