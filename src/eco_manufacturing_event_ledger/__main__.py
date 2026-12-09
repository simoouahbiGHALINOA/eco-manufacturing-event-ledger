"""Run a synthetic manufacturing batch and quality-release example."""

from pathlib import Path
from tempfile import TemporaryDirectory

from . import EcoManufacturingEventLedgerStore


def main() -> None:
    with TemporaryDirectory() as directory:
        store = EcoManufacturingEventLedgerStore(Path(directory) / "manufacturing.sqlite")
        store.open_batch(
            batch_id="demo-batch",
            product_code="VALVE-01",
            planned_quantity=5,
            recipe_revision="demo-rev-1",
            source_ref="demo:work-order-1",
            occurred_at="2026-01-15T08:00:00Z",
        )
        store.record_operation(
            batch_id="demo-batch",
            operation_id="demo-op-1",
            work_center="demo-cell",
            machine_id="demo-press",
            operator_id="demo-operator",
            completed_quantity=5,
            source_ref="demo:mes-run-1",
            occurred_at="2026-01-15T09:00:00Z",
        )
        store.record_inspection(
            batch_id="demo-batch",
            inspection_id="demo-qc-1",
            sample_quantity=5,
            passed_quantity=5,
            inspector_id="demo-inspector",
            source_ref="demo:qms-report-1",
            occurred_at="2026-01-15T10:00:00Z",
        )
        store.release_batch(
            batch_id="demo-batch",
            release_authority="demo-quality-lead",
            source_ref="demo:qms-release-1",
            occurred_at="2026-01-15T10:30:00Z",
        )
        print(store.batch_status(batch_id="demo-batch"))
        print(f"verified={store.verify()}")


if __name__ == "__main__":
    main()
