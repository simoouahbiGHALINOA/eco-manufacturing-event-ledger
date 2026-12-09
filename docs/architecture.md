# Architecture: manufacturing production and quality provenance

## Domain boundary

The lifecycle is `batch_opened` → one or more `production_completed` events → one or more `quality_inspected` events → `batch_released`. The opening event fixes the product, recipe revision, and planned quantity. Production rows identify operation, work center, machine, operator, and source record; quality rows identify inspection, inspector, sample and passed counts, and source report. Release records the authorizing person and source.

## Write path

Each write validates its fields, begins a SQLite `IMMEDIATE` transaction, verifies and replays all existing events into batch state, then applies the proposed transition. Invalid transitions roll back atomically. Batch IDs, operation IDs, and inspection IDs are unique in their respective scopes. Production cannot exceed plan; cumulative inspection counts cannot exceed produced quantity. Release requires completed planned production, complete inspection-count coverage, and zero failed units. This count-based demonstration does not identify individual serial-numbered units. Subsequent ledger writes to a released batch are rejected.

## Integrity and provenance

Events are canonical JSON with a monotonically increasing sequence. Each SHA-256 digest covers the sequence, prior digest, and exact JSON payload. Verification checks the whole chain plus every domain transition, so a valid hash alone cannot make an impossible lifecycle valid. Source references, actors, equipment, recipe revision, and normalized UTC timestamps stay attached to their event.

`events()` returns the verified history; `batch_status()` derives quantities and release state by replay. These reads raise `LedgerIntegrityError` if stored records are malformed or altered. `verify()` returns `False` on integrity failure.

## Persistence and boundaries

The implementation depends only on Python's standard library and local SQLite. It is an offline synthetic example, not a certified QMS/MES or authenticated audit system. The hash chain is not signed or externally anchored; a database writer can rewrite the complete chain. Identity, external ERP/MES/QMS integrations, distributed transactions, and production hosting are intentionally excluded.
