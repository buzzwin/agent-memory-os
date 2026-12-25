"""Run the same deterministic retrieval tasks against three SDK strategies."""

import argparse
import json
import platform
from decimal import Decimal
from pathlib import Path
from statistics import mean, pvariance
from tempfile import TemporaryDirectory
from time import perf_counter

from agent_memory_sdk import MemoryManager, MemoryType
from agent_memory_sdk.events import SQLiteEventJournal
from agent_memory_sdk.events.economics import CostCategory, CostLedger, CostRecord
from agent_memory_sdk.events.models import json_bytes
from agent_memory_sdk.events.strategies import (
    EventHistoryStrategy,
    HybridMemoryStrategy,
    RetrievalRequest,
    SemanticMemoryStrategy,
)

from .scenarios import SCENARIOS

STRATEGIES = ("semantic", "event_history", "hybrid")
RESULT_LIMIT = 5
CONTEXT_BUDGET_BYTES = 8192


def _note(event):
    return json.dumps(event.payload, sort_keys=True)


def _verify(result, scenario):
    candidates = []
    eligible = []
    for item in result.items:
        fields = item.content
        if item.kind == "memory":
            fields = json.loads(fields)
        if fields.get("topic") == scenario.topic:
            eligible.append(item)
            if fields.get("answer") is not None:
                candidates.append((fields["revision"], fields["answer"]))
    selected = max(candidates, key=lambda candidate: candidate[0], default=None)
    evidence_ids = {ref for item in eligible for ref in item.source_event_ids}
    provenance = sum(
        bool(item.source_event_ids)
        and all(ref in result.evidence for ref in item.source_event_ids)
        for item in eligible
    )
    return {
        "verified": selected is not None and selected[1] == scenario.answers[-1],
        "relevant_items": len(eligible),
        "items": len(result.items),
        "verified_provenance_items": provenance,
        "stale_items": sum(
            revision < len(scenario.answers) for revision, _ in candidates
        ),
        "conflict_detected": len(
            {
                result.evidence[ref].payload["answer"]
                for ref in evidence_ids
                if ref in result.evidence
            }
        )
        > 1,
    }


def _trial(name, trial, rate, telemetry, scenarios):
    ledger = CostLedger()

    def cost(category, key, elapsed):
        if rate is None:
            return []
        record = CostRecord(
            f"{name}:{trial}:{key}", category, rate * Decimal(str(elapsed)), "estimated"
        )
        ledger.record(record)
        return [record]

    with TemporaryDirectory() as directory:
        path = Path(directory)
        preparation = {}
        journal = semantic = None
        events = [event for scenario in scenarios for event in scenario.events()]
        if name != "semantic":
            started = perf_counter()
            journal = SQLiteEventJournal(
                path / "events.sqlite", tenant_id="bench", agent_id="bench"
            )
            for start in range(0, len(events), 100):
                journal.append_events(events[start : start + 100])
            preparation["ingestion_seconds"] = perf_counter() - started
            cost(CostCategory.INGESTION, "ingestion", preparation["ingestion_seconds"])
        if name != "event_history":
            started = perf_counter()
            manager = MemoryManager(
                store_type="sqlite", db_path=str(path / "memories.sqlite")
            )
            for scenario in scenarios:
                event = list(scenario.events())[-1]
                if not scenario.preserve_in_summary:
                    event.payload["answer"] = None
                manager.add_memory(
                    _note(event),
                    MemoryType.SEMANTIC,
                    "bench",
                    event.session_id,
                    metadata={"source": event.event_id},
                )
            semantic = SemanticMemoryStrategy(
                manager,
                tenant_id="bench",
                agent_id="bench",
                source_event_id=lambda memory: memory.metadata.get("source"),
            )
            preparation["consolidation_and_index_seconds"] = perf_counter() - started
            cost(
                CostCategory.CONSOLIDATION,
                "consolidation",
                preparation["consolidation_and_index_seconds"],
            )
        preparation["storage_bytes"] = sum(
            file.stat().st_size for file in path.iterdir()
        )
        preparation_cost = ledger.total()
        strategy = semantic
        if name == "event_history":
            strategy = EventHistoryStrategy(journal)
        elif name == "hybrid":
            strategy = HybridMemoryStrategy(semantic, journal)
        results = []
        for scenario in scenarios:
            started = perf_counter()
            result = strategy.search_memory(
                RetrievalRequest(
                    text=scenario.topic,
                    session_id=scenario.session,
                    limit=RESULT_LIMIT,
                )
            )
            context_started = perf_counter()
            context_bytes = len(
                json_bytes(
                    result.model_dump(mode="json", exclude={"latency_seconds", "cost"})
                )
            )
            while result.items and context_bytes > CONTEXT_BUDGET_BYTES:
                result.items.pop()
                refs = {ref for item in result.items for ref in item.source_event_ids}
                result.evidence = {
                    key: value for key, value in result.evidence.items() if key in refs
                }
                context_bytes = len(
                    json_bytes(
                        result.model_dump(
                            mode="json", exclude={"latency_seconds", "cost"}
                        )
                    )
                )
            context_seconds = perf_counter() - context_started
            verification_started = perf_counter()
            metrics = _verify(result, scenario)
            verification_seconds = perf_counter() - verification_started
            elapsed = perf_counter() - started
            query_costs = (
                cost(
                    CostCategory.RETRIEVAL,
                    f"{scenario.name}:retrieve",
                    result.latency_seconds,
                )
                + cost(CostCategory.CONTEXT, f"{scenario.name}:pack", context_seconds)
                + cost(
                    CostCategory.VERIFICATION,
                    f"{scenario.name}:verify",
                    verification_seconds,
                )
            )
            if telemetry is not None and rate is not None:
                telemetry.record_task(
                    name, verified=metrics["verified"], costs=query_costs
                )
            results.append(
                {
                    "scenario": scenario.name,
                    **metrics,
                    "context_bytes": context_bytes,
                    "latency_seconds": result.latency_seconds,
                    "end_to_end_seconds": elapsed,
                }
            )

    verified = sum(item["verified"] for item in results)
    items = sum(item["items"] for item in results)
    relevant = sum(item["relevant_items"] for item in results)
    conflicting = {
        scenario.name for scenario in scenarios if len(set(scenario.answers)) > 1
    }
    return {
        "verified": verified,
        "task_success_rate": verified / len(results),
        "retrieval_precision": relevant / items if items else None,
        "provenance_completeness": (
            sum(item["verified_provenance_items"] for item in results) / relevant
            if relevant
            else None
        ),
        "stale_item_rate": (
            sum(item["stale_items"] for item in results) / relevant
            if relevant
            else None
        ),
        "contradiction_detection_rate": (
            sum(
                item["conflict_detected"]
                for item in results
                if item["scenario"] in conflicting
            )
            / len(conflicting)
            if conflicting
            else None
        ),
        "mean_retrieval_seconds": mean(item["latency_seconds"] for item in results),
        "mean_end_to_end_seconds": mean(item["end_to_end_seconds"] for item in results),
        "mean_context_bytes": mean(item["context_bytes"] for item in results),
        "preparation": preparation,
        "preparation_cost_usd": (
            None if preparation_cost is None else str(preparation_cost)
        ),
        "query_cost_usd": (
            None if preparation_cost is None else str(ledger.total() - preparation_cost)
        ),
        "cost_per_verified_task_usd": (
            str(ledger.cost_per_verified_task(verified))
            if rate is not None and verified
            else None
        ),
        "results": results,
    }


def compare_memory_strategies(
    trials=3, *, rate=None, telemetry=None, scenarios=SCENARIOS
):
    """Return raw trials and variation using identical tasks and context budgets."""
    if type(trials) is not int or not 1 <= trials <= 100:
        raise ValueError("trials must be between 1 and 100")
    if rate is not None and (
        not isinstance(rate, Decimal) or not rate.is_finite() or rate < 0
    ):
        raise ValueError("rate must be a finite, nonnegative Decimal")
    scenarios = tuple(scenarios)
    if not scenarios or len({scenario.name for scenario in scenarios}) != len(
        scenarios
    ):
        raise ValueError("provide distinct, nonempty benchmark scenarios")
    results = {name: [] for name in STRATEGIES}
    for trial in range(trials):
        offset = trial % len(STRATEGIES)
        for name in STRATEGIES[offset:] + STRATEGIES[:offset]:
            results[name].append(_trial(name, trial, rate, telemetry, scenarios))
    strategies = {}
    for name, runs in results.items():
        metrics = {}
        for key in (
            "task_success_rate",
            "retrieval_precision",
            "provenance_completeness",
            "stale_item_rate",
            "contradiction_detection_rate",
            "mean_retrieval_seconds",
            "mean_end_to_end_seconds",
            "mean_context_bytes",
            "cost_per_verified_task_usd",
        ):
            values = [float(run[key]) for run in runs if run[key] is not None]
            metrics[key] = (
                {"mean": mean(values), "variance": pvariance(values)}
                if values
                else None
            )
        strategies[name] = {"metrics": metrics, "trials": runs}
    return {
        "dataset": "synthetic-v1",
        "tasks_per_trial": len(scenarios),
        "events_per_trial": sum(len(s.answers) for s in scenarios),
        "environment": {
            "platform": platform.platform(),
            "python": platform.python_version(),
            "model": None,
        },
        "result_limit": RESULT_LIMIT,
        "context_budget_bytes": CONTEXT_BUDGET_BYTES,
        "cost_basis": None if rate is None else "estimated_wall_time_usd",
        "estimated_usd_per_second": None if rate is None else str(rate),
        "strategies": strategies,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trials", type=int, default=3)
    parser.add_argument("--estimated-usd-per-second", type=Decimal)
    args = parser.parse_args()
    print(
        json.dumps(
            compare_memory_strategies(args.trials, rate=args.estimated_usd_per_second),
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
