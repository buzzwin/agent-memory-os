"""Cost records and an optional adapter for AgentMeter's public task API."""

from dataclasses import dataclass
from decimal import Decimal
from enum import Enum
from typing import Iterable, Optional, Protocol


class CostCategory(str, Enum):
    INGESTION = "event_ingestion"
    STORAGE = "storage"
    EMBEDDING = "embedding"
    CONSOLIDATION = "consolidation"
    RETRIEVAL = "retrieval"
    CONTEXT = "context_reconstruction"
    INFERENCE = "model_inference"
    VERIFICATION = "verification"
    RETRY = "retry"
    HUMAN = "human_intervention"
    REMEDIATION = "error_remediation"


@dataclass(frozen=True)
class CostRecord:
    measurement_id: str
    category: CostCategory
    amount: Decimal
    basis: str

    def __post_init__(self):
        if not self.measurement_id or self.basis not in ("measured", "estimated"):
            raise ValueError("cost requires an ID and a measured or estimated basis")
        if (
            not isinstance(self.amount, Decimal)
            or not self.amount.is_finite()
            or self.amount < 0
        ):
            raise ValueError("cost must be a finite, nonnegative Decimal")


class CostLedger:
    """A single-currency ledger with idempotent measurement IDs."""

    def __init__(self):
        self._records = {}

    @property
    def records(self):
        return tuple(self._records.values())

    def record(self, cost: CostRecord):
        previous = self._records.get(cost.measurement_id)
        if previous is not None and previous != cost:
            raise ValueError("measurement ID already records a different charge")
        self._records[cost.measurement_id] = cost

    def total(self) -> Optional[Decimal]:
        if not self._records:
            return None
        return sum((item.amount for item in self._records.values()), Decimal(0))

    def cost_per_verified_task(self, verified: int) -> Optional[Decimal]:
        total = self.total()
        return total / verified if verified > 0 and total is not None else None


class TaskTelemetry(Protocol):
    def record_task(
        self, name: str, *, verified: bool, costs: Iterable[CostRecord]
    ) -> None: ...


class AgentMeterTelemetry:
    """Use a caller-supplied AgentMeter instance. Amounts use the meter's currency."""

    def __init__(self, meter):
        self._meter = meter

    def record_task(
        self, name: str, *, verified: bool, costs: Iterable[CostRecord]
    ) -> None:
        ledger = CostLedger()
        for cost in costs:
            ledger.record(cost)
        with self._meter.task(name) as task:
            record_cost = getattr(task, "record_cost", None)
            for cost in ledger.records:
                if record_cost is None:
                    task.tool_call(
                        f"memory.{cost.category.value}.{cost.basis}", cost=cost.amount
                    )
                else:
                    record_cost(
                        f"memory.{cost.category.value}",
                        cost=cost.amount,
                        basis=cost.basis,
                        measurement_id=cost.measurement_id,
                    )
            if verified:
                task.success()
            else:
                task.failure()
