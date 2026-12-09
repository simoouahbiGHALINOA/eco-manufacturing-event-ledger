# eco-manufacturing-event-ledger

An offline, append-only provenance ledger for manufacturing batches. It captures the planned recipe and quantity, attributable production operations, quality inspections, and authorized release as a verifiable event chain.

## Manufacturing rules

- Each batch opens once with a product, recipe revision, and positive planned quantity.
- Production operations identify a work center, machine, operator, and source record; duplicate operation IDs and production beyond plan are rejected.
- Quality inspections identify an inspector and source report, cannot cumulatively exceed produced quantity, and distinguish passed from rejected units. The example uses counts, not serialized unit identities.
- Release is recorded only after the plan is complete, all produced units have been inspected, and all inspected units pass. A released batch cannot be changed through the ledger API.
- Canonical event payloads are linked by SHA-256 digests. Verification checks sequence, digest chain, schema, and all batch lifecycle rules.

## Run the synthetic example

Python 3.11+ is required. The implementation uses only the standard library.

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -e .
.venv\Scripts\python -m eco_manufacturing_event_ledger
```

The CLI records a synthetic batch lifecycle in a temporary SQLite database, prints the result and verification status, then removes the database.

## Use the ledger

```python
from eco_manufacturing_event_ledger import EcoManufacturingEventLedgerStore

ledger = EcoManufacturingEventLedgerStore("manufacturing.sqlite")
ledger.open_batch(
    batch_id="batch-42",
    product_code="PUMP-A",
    planned_quantity=4,
    recipe_revision="rev-3",
    source_ref="erp:work-order-42",
    occurred_at="2026-06-02T08:00:00+02:00",
)
ledger.record_operation(
    batch_id="batch-42",
    operation_id="op-1",
    work_center="assembly-cell-4",
    machine_id="press-8",
    operator_id="operator-12",
    completed_quantity=4,
    source_ref="mes:execution-1",
    occurred_at="2026-06-02T07:15:00Z",
)
ledger.record_inspection(
    batch_id="batch-42",
    inspection_id="qc-1",
    sample_quantity=4,
    passed_quantity=4,
    inspector_id="inspector-9",
    source_ref="qms:report-1",
    occurred_at="2026-06-02T09:00:00Z",
)
ledger.release_batch(
    batch_id="batch-42",
    release_authority="quality-lead-2",
    source_ref="qms:release-42",
    occurred_at="2026-06-02T09:30:00Z",
)
print(ledger.batch_status(batch_id="batch-42"))
print(ledger.verify())  # True
```

Invalid domain transitions raise `ValueError`; invalid persisted history raises `LedgerIntegrityError` on reads/appends and makes `verify()` return `False`.

## Validate

```powershell
.venv\Scripts\python -m pip install -e '.[dev]'
python -m unittest discover -s tests -v
ruff check .
python -m compileall -q src tests
```

See [architecture](docs/architecture.md) and the [project page](docs/index.html).

## Scope and limitations

This is a local synthetic example, not a certified quality-management system. A plain hash chain is tamper-evident, not signed or authenticated; users with direct database write access can rewrite the full chain. External MES/QMS/ERP integrations, identity, distributed coordination, and production hosting are out of scope.
