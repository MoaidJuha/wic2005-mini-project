# ADR 004: Safe change pipeline and concurrency control

## What we had to decide
Teras Hub wants every change to go through code, never by hand, and two contractors may apply at the same time. If both submit against the same starting state, we must decide which plan wins and prove that neither approved change is silently lost.

## Options considered
1. **Last-write-wins.** Each apply just overwrites state. Simplest, but two concurrent applies both see success and one is silently lost.
2. **Advisory lock.** A lock while applying. Safe, blocks callers.
3. **Optimistic concurrency with If-Match.** Every apply carries the version it planned against. Stale applies are rejected with 409, so the caller re-plans. Non-blocking and lossless.

## What we chose
Option 3. `POST /apply` requires `If-Match: <version>`. On success the version increments. On a stale version the API returns 409 with the current state so the caller can re-plan. `GET /history` is append-only: every attempt, accepted or rejected, is recorded.

The pipeline (`pipeline/sync.py`) does check → plan → apply → verify. On 409 it re-reads state and re-plans.

## Evidence
- `evidence/c4/idempotent.txt`: pipeline run twice; second run is a no-op (same version).
- `evidence/c4/drift.txt`: a direct API change (bypassing the pipeline) is detected and re-applied on the next sync.
- `evidence/c4/curveball.txt`: two concurrent applies with the same If-Match. One 200, one 409. History shows both.

## What it costs
- Clients must retry on 409.
- Versioning is per-state, not per-key; a distributed deployment would need finer granularity.
- The 409 body includes current state so the caller does not need another round-trip.

## When we would revisit
If Teras Hub needed a single global ordering across sites, we would move to a database transaction. For two contractors and one building, optimistic concurrency is enough.
