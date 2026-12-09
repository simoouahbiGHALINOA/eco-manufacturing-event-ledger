import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from eco_manufacturing_event_ledger import (
    EcoManufacturingEventLedgerStore,
    LedgerIntegrityError,
)


class StoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.database = Path(self.temporary_directory.name) / "manufacturing.sqlite"
        self.store = EcoManufacturingEventLedgerStore(self.database)

    def tearDown(self) -> None:
        self.temporary_directory.cleanup()

    def open_batch(self, planned_quantity: int = 4) -> dict[str, object]:
        return self.store.open_batch(
            batch_id="batch-42",
            product_code="PUMP-A",
            planned_quantity=planned_quantity,
            recipe_revision="rev-3",
            source_ref="erp:work-order-42",
            occurred_at="2026-06-02T08:00:00+02:00",
        )

    def operation(self, **overrides: object) -> dict[str, object]:
        values: dict[str, object] = {
            "batch_id": "batch-42",
            "operation_id": "op-1",
            "work_center": "assembly-cell-4",
            "machine_id": "press-8",
            "operator_id": "operator-12",
            "completed_quantity": 4,
            "source_ref": "mes:execution-1",
            "occurred_at": "2026-06-02T07:15:00Z",
        }
        values.update(overrides)
        return self.store.record_operation(**values)  # type: ignore[arg-type]

    def inspection(self, **overrides: object) -> dict[str, object]:
        values: dict[str, object] = {
            "batch_id": "batch-42",
            "inspection_id": "qc-1",
            "sample_quantity": 4,
            "passed_quantity": 4,
            "inspector_id": "inspector-9",
            "source_ref": "qms:report-1",
            "occurred_at": "2026-06-02T09:00:00Z",
        }
        values.update(overrides)
        return self.store.record_inspection(**values)  # type: ignore[arg-type]

    def release(self) -> dict[str, object]:
        return self.store.release_batch(
            batch_id="batch-42",
            release_authority="quality-lead-2",
            source_ref="qms:release-42",
            occurred_at="2026-06-02T09:30:00Z",
        )

    def test_batch_production_inspection_and_release_chain(self) -> None:
        opened = self.open_batch()
        production = self.operation()
        inspection = self.inspection()
        released = self.release()

        self.assertEqual([opened["sequence"], production["sequence"], inspection["sequence"],
                          released["sequence"]], [1, 2, 3, 4])
        self.assertEqual(
            self.store.batch_status(batch_id="batch-42"),
            {
                "batch_id": "batch-42",
                "product_code": "PUMP-A",
                "planned_quantity": 4,
                "produced_quantity": 4,
                "inspected_quantity": 4,
                "passed_quantity": 4,
                "rejected_quantity": 0,
                "released": True,
            },
        )
        self.assertEqual(self.store.events()[0]["payload"]["source_ref"], "erp:work-order-42")
        self.assertTrue(self.store.verify())

    def test_inspection_cannot_exceed_completed_production(self) -> None:
        self.open_batch()
        self.operation(completed_quantity=2)

        with self.assertRaisesRegex(ValueError, "exceeds produced quantity"):
            self.inspection(sample_quantity=3, passed_quantity=3)

        self.assertEqual(len(self.store.events()), 2)

    def test_release_requires_full_production_and_passed_inspection(self) -> None:
        self.open_batch()
        self.operation(completed_quantity=3)
        with self.assertRaisesRegex(ValueError, "planned quantity"):
            self.release()

        self.operation(operation_id="op-2", completed_quantity=1)
        self.inspection(passed_quantity=3)
        with self.assertRaisesRegex(ValueError, "failed quality"):
            self.release()

        status = self.store.batch_status(batch_id="batch-42")
        self.assertFalse(status["released"])
        self.assertEqual(status["rejected_quantity"], 1)

    def test_duplicate_identifiers_and_released_batches_are_rejected(self) -> None:
        self.open_batch()
        self.operation()
        with self.assertRaisesRegex(ValueError, "operation_id has already"):
            self.operation(completed_quantity=1)
        self.inspection()
        self.release()
        with self.assertRaisesRegex(ValueError, "released batches are immutable"):
            self.operation(operation_id="op-late", completed_quantity=1)

    def test_invalid_plan_and_naive_timestamp_are_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "positive integer"):
            self.open_batch(planned_quantity=0)
        with self.assertRaisesRegex(ValueError, "include a timezone"):
            self.store.open_batch(
                batch_id="batch-42",
                product_code="PUMP-A",
                planned_quantity=1,
                recipe_revision="rev-3",
                source_ref="erp:work-order-42",
                occurred_at="2026-06-02T08:00:00",
            )
        with self.assertRaisesRegex(ValueError, "from zero to sample_quantity"):
            self.store.record_inspection(
                batch_id="batch-42",
                inspection_id="qc-1",
                sample_quantity=1,
                passed_quantity=2,
                inspector_id="inspector-9",
                source_ref="qms:report-1",
                occurred_at="2026-06-02T09:00:00Z",
            )
        self.assertEqual(self.store.events(), [])

    def test_tampering_breaks_verification_and_status_reads(self) -> None:
        self.open_batch()
        with closing(sqlite3.connect(self.database)) as connection:
            with connection:
                connection.execute(
                    "UPDATE events SET digest = ? WHERE sequence = 1",
                    ("0" * 64,),
                )

        self.assertFalse(self.store.verify())
        with self.assertRaises(LedgerIntegrityError):
            self.store.batch_status(batch_id="batch-42")

    def test_unknown_batch_status_is_a_key_error(self) -> None:
        with self.assertRaisesRegex(KeyError, "unknown batch"):
            self.store.batch_status(batch_id="missing")


if __name__ == "__main__":
    unittest.main()
