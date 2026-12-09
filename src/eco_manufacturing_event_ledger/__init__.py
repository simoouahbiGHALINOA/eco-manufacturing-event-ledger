"""Offline production and quality provenance event ledger."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class LedgerIntegrityError(RuntimeError):
    """Raised when persisted manufacturing history is malformed or altered."""


def _text(value: object, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty string")
    return value.strip()


def _positive_integer(value: object, field: str) -> int:
    if type(value) is not int or value <= 0:
        raise ValueError(f"{field} must be a positive integer")
    return value


def _timestamp(value: object) -> str:
    if not isinstance(value, str):
        raise ValueError("occurred_at must be an ISO-8601 timestamp with a timezone")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as error:
        raise ValueError("occurred_at must be an ISO-8601 timestamp with a timezone") from error
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("occurred_at must include a timezone")
    return parsed.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _canonical(payload: dict[str, object]) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


class EcoManufacturingEventLedgerStore:
    """Append-only ledger for batch setup, production, quality, and release events."""

    def __init__(self, database: str | Path) -> None:
        self.database = str(database)
        with closing(sqlite3.connect(self.database)) as connection:
            connection.execute(
                "CREATE TABLE IF NOT EXISTS events "
                "(sequence INTEGER PRIMARY KEY, payload TEXT NOT NULL, digest TEXT NOT NULL)"
            )

    def open_batch(
        self,
        *,
        batch_id: str,
        product_code: str,
        planned_quantity: int,
        recipe_revision: str,
        source_ref: str,
        occurred_at: str,
    ) -> dict[str, object]:
        payload: dict[str, object] = {
            "kind": "batch_opened",
            "batch_id": _text(batch_id, "batch_id"),
            "product_code": _text(product_code, "product_code"),
            "planned_quantity": _positive_integer(planned_quantity, "planned_quantity"),
            "recipe_revision": _text(recipe_revision, "recipe_revision"),
            "source_ref": _text(source_ref, "source_ref"),
            "occurred_at": _timestamp(occurred_at),
        }
        return self._append(payload)

    def record_operation(
        self,
        *,
        batch_id: str,
        operation_id: str,
        work_center: str,
        machine_id: str,
        operator_id: str,
        completed_quantity: int,
        source_ref: str,
        occurred_at: str,
    ) -> dict[str, object]:
        payload: dict[str, object] = {
            "kind": "production_completed",
            "batch_id": _text(batch_id, "batch_id"),
            "operation_id": _text(operation_id, "operation_id"),
            "work_center": _text(work_center, "work_center"),
            "machine_id": _text(machine_id, "machine_id"),
            "operator_id": _text(operator_id, "operator_id"),
            "completed_quantity": _positive_integer(completed_quantity, "completed_quantity"),
            "source_ref": _text(source_ref, "source_ref"),
            "occurred_at": _timestamp(occurred_at),
        }
        return self._append(payload)

    def record_inspection(
        self,
        *,
        batch_id: str,
        inspection_id: str,
        sample_quantity: int,
        passed_quantity: int,
        inspector_id: str,
        source_ref: str,
        occurred_at: str,
    ) -> dict[str, object]:
        sample_quantity = _positive_integer(sample_quantity, "sample_quantity")
        if type(passed_quantity) is not int or not 0 <= passed_quantity <= sample_quantity:
            raise ValueError("passed_quantity must be an integer from zero to sample_quantity")
        payload: dict[str, object] = {
            "kind": "quality_inspected",
            "batch_id": _text(batch_id, "batch_id"),
            "inspection_id": _text(inspection_id, "inspection_id"),
            "sample_quantity": sample_quantity,
            "passed_quantity": passed_quantity,
            "inspector_id": _text(inspector_id, "inspector_id"),
            "source_ref": _text(source_ref, "source_ref"),
            "occurred_at": _timestamp(occurred_at),
        }
        return self._append(payload)

    def release_batch(
        self,
        *,
        batch_id: str,
        release_authority: str,
        source_ref: str,
        occurred_at: str,
    ) -> dict[str, object]:
        payload: dict[str, object] = {
            "kind": "batch_released",
            "batch_id": _text(batch_id, "batch_id"),
            "release_authority": _text(release_authority, "release_authority"),
            "source_ref": _text(source_ref, "source_ref"),
            "occurred_at": _timestamp(occurred_at),
        }
        return self._append(payload)

    def batch_status(self, *, batch_id: str) -> dict[str, object]:
        batch_id = _text(batch_id, "batch_id")
        connection = sqlite3.connect(self.database)
        try:
            _, batches = self._read_history(connection)
            if batch_id not in batches:
                raise KeyError(f"unknown batch: {batch_id}")
            state = batches[batch_id]
            return {
                "batch_id": batch_id,
                "product_code": state["product_code"],
                "planned_quantity": state["planned_quantity"],
                "produced_quantity": state["produced_quantity"],
                "inspected_quantity": state["inspected_quantity"],
                "passed_quantity": state["passed_quantity"],
                "rejected_quantity": state["inspected_quantity"] - state["passed_quantity"],
                "released": state["released"],
            }
        except (sqlite3.DatabaseError, ValueError, TypeError) as error:
            raise LedgerIntegrityError("manufacturing event history is invalid") from error
        finally:
            connection.close()

    def events(self) -> list[dict[str, object]]:
        connection = sqlite3.connect(self.database)
        try:
            records, _ = self._read_history(connection)
            return records
        except (sqlite3.DatabaseError, ValueError, TypeError) as error:
            raise LedgerIntegrityError("manufacturing event history is invalid") from error
        finally:
            connection.close()

    def verify(self) -> bool:
        connection = sqlite3.connect(self.database)
        try:
            self._read_history(connection)
            return True
        except (sqlite3.DatabaseError, ValueError, KeyError, TypeError, json.JSONDecodeError):
            return False
        finally:
            connection.close()

    def _append(self, payload: dict[str, object]) -> dict[str, object]:
        connection = sqlite3.connect(self.database, timeout=10)
        try:
            connection.execute("BEGIN IMMEDIATE")
            try:
                records, batches = self._read_history(connection)
            except (sqlite3.DatabaseError, ValueError, KeyError, TypeError) as error:
                raise LedgerIntegrityError("manufacturing event history is invalid") from error
            self._apply(payload, batches)
            sequence = len(records) + 1
            previous = "0" * 64 if not records else str(records[-1]["digest"])
            encoded = _canonical(payload)
            digest = hashlib.sha256(
                f"{sequence}\0{previous}\0{encoded}".encode("utf-8")
            ).hexdigest()
            connection.execute(
                "INSERT INTO events(sequence, payload, digest) VALUES (?, ?, ?)",
                (sequence, encoded, digest),
            )
            connection.commit()
            return {"sequence": sequence, "payload": payload, "digest": digest}
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def _read_history(
        self, connection: sqlite3.Connection
    ) -> tuple[list[dict[str, object]], dict[str, dict[str, Any]]]:
        rows = connection.execute(
            "SELECT sequence, payload, digest FROM events ORDER BY sequence"
        ).fetchall()
        records: list[dict[str, object]] = []
        batches: dict[str, dict[str, Any]] = {}
        previous = "0" * 64
        for expected_sequence, (sequence, encoded, digest) in enumerate(rows, start=1):
            if sequence != expected_sequence:
                raise ValueError("event sequence is not contiguous")
            payload = json.loads(encoded)
            if not isinstance(payload, dict) or _canonical(payload) != encoded:
                raise ValueError("event payload is not canonical JSON")
            expected_digest = hashlib.sha256(
                f"{sequence}\0{previous}\0{encoded}".encode("utf-8")
            ).hexdigest()
            if digest != expected_digest:
                raise ValueError("event digest does not match")
            self._apply(payload, batches)
            records.append({"sequence": sequence, "payload": payload, "digest": digest})
            previous = digest
        return records, batches

    @staticmethod
    def _apply(payload: dict[str, Any], batches: dict[str, dict[str, Any]]) -> None:
        kind = payload.get("kind")
        batch_id = _text(payload.get("batch_id"), "batch_id")
        _text(payload.get("source_ref"), "source_ref")
        _timestamp(payload.get("occurred_at"))
        if kind == "batch_opened":
            expected = {
                "kind", "batch_id", "product_code", "planned_quantity", "recipe_revision",
                "source_ref", "occurred_at",
            }
            if payload.keys() != expected:
                raise ValueError("batch setup fields are invalid")
            if batch_id in batches:
                raise ValueError("batch_id has already been opened")
            batches[batch_id] = {
                "product_code": _text(payload.get("product_code"), "product_code"),
                "planned_quantity": _positive_integer(
                    payload.get("planned_quantity"), "planned_quantity"
                ),
                "recipe_revision": _text(payload.get("recipe_revision"), "recipe_revision"),
                "produced_quantity": 0,
                "inspected_quantity": 0,
                "passed_quantity": 0,
                "operation_ids": set(),
                "inspection_ids": set(),
                "released": False,
            }
            return
        if batch_id not in batches:
            raise ValueError(f"batch has not been opened: {batch_id}")
        state = batches[batch_id]
        if state["released"]:
            raise ValueError("released batches are immutable")
        if kind == "production_completed":
            expected = {
                "kind", "batch_id", "operation_id", "work_center", "machine_id",
                "operator_id", "completed_quantity", "source_ref", "occurred_at",
            }
            if payload.keys() != expected:
                raise ValueError("production event fields are invalid")
            operation_id = _text(payload.get("operation_id"), "operation_id")
            quantity = _positive_integer(payload.get("completed_quantity"), "completed_quantity")
            for field in ("work_center", "machine_id", "operator_id"):
                _text(payload.get(field), field)
            if operation_id in state["operation_ids"]:
                raise ValueError("operation_id has already been recorded for this batch")
            if state["produced_quantity"] + quantity > state["planned_quantity"]:
                raise ValueError("production quantity exceeds the batch plan")
            state["operation_ids"].add(operation_id)
            state["produced_quantity"] += quantity
            return
        if kind == "quality_inspected":
            expected = {
                "kind", "batch_id", "inspection_id", "sample_quantity", "passed_quantity",
                "inspector_id", "source_ref", "occurred_at",
            }
            if payload.keys() != expected:
                raise ValueError("quality event fields are invalid")
            inspection_id = _text(payload.get("inspection_id"), "inspection_id")
            sample = _positive_integer(payload.get("sample_quantity"), "sample_quantity")
            passed = payload.get("passed_quantity")
            _text(payload.get("inspector_id"), "inspector_id")
            if type(passed) is not int or not 0 <= passed <= sample:
                raise ValueError("passed_quantity must be from zero to sample_quantity")
            if inspection_id in state["inspection_ids"]:
                raise ValueError("inspection_id has already been recorded for this batch")
            if state["inspected_quantity"] + sample > state["produced_quantity"]:
                raise ValueError("inspection quantity exceeds produced quantity")
            state["inspection_ids"].add(inspection_id)
            state["inspected_quantity"] += sample
            state["passed_quantity"] += passed
            return
        if kind == "batch_released":
            expected = {
                "kind", "batch_id", "release_authority", "source_ref", "occurred_at"
            }
            if payload.keys() != expected:
                raise ValueError("release event fields are invalid")
            _text(payload.get("release_authority"), "release_authority")
            if state["produced_quantity"] != state["planned_quantity"]:
                raise ValueError("batch cannot be released before its planned quantity is produced")
            if state["inspected_quantity"] != state["produced_quantity"]:
                raise ValueError("batch cannot be released before all produced units are inspected")
            if state["passed_quantity"] != state["produced_quantity"]:
                raise ValueError("batch cannot be released with failed quality checks")
            state["released"] = True
            return
        raise ValueError(f"unsupported manufacturing event kind: {kind!r}")


__all__ = ["EcoManufacturingEventLedgerStore", "LedgerIntegrityError"]
