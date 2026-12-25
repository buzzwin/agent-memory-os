from decimal import Decimal

import pytest

from agent_memory_sdk.events.economics import (
    AgentMeterTelemetry,
    CostCategory,
    CostLedger,
    CostRecord,
)
from benchmarks.run import compare_memory_strategies


def test_costs_are_idempotent_and_include_failed_attempts():
    ledger = CostLedger()
    assert ledger.cost_per_verified_task(1) is None
    successful = CostRecord(
        "query-1", CostCategory.RETRIEVAL, Decimal("0.03"), "estimated"
    )
    failed = CostRecord("query-2", CostCategory.RETRIEVAL, Decimal("0.01"), "measured")
    ledger.record(successful)
    ledger.record(successful)
    ledger.record(failed)
    assert ledger.cost_per_verified_task(1) == Decimal("0.04")
    assert ledger.cost_per_verified_task(0) is None
    with pytest.raises(ValueError, match="different charge"):
        ledger.record(
            CostRecord("query-1", CostCategory.RETRY, Decimal("0.03"), "estimated")
        )


def test_synthetic_comparison_repeats_verification_and_reports_separate_costs():
    report = compare_memory_strategies(2, rate=Decimal("0.0001"))
    assert report["tasks_per_trial"] == 10
    names = {
        case["scenario"]
        for case in report["strategies"]["semantic"]["trials"][0]["results"]
    }
    for run in report["strategies"].values():
        assert len(run["trials"]) == 2
        assert run["metrics"]["task_success_rate"]["variance"] == 0
        for trial in run["trials"]:
            assert {case["scenario"] for case in trial["results"]} == names
            assert all(
                case["context_bytes"] <= report["context_budget_bytes"]
                for case in trial["results"]
            )
            total = Decimal(trial["preparation_cost_usd"]) + Decimal(
                trial["query_cost_usd"]
            )
            assert (
                Decimal(trial["cost_per_verified_task_usd"])
                == total / trial["verified"]
            )


def test_optional_agentmeter_records_verified_outcomes_and_costs():
    agentmeter = pytest.importorskip("agentmeter")
    meter = agentmeter.AgentMeter()
    adapter = AgentMeterTelemetry(meter)
    cost = CostRecord("query", CostCategory.RETRIEVAL, Decimal("0.01"), "measured")
    adapter.record_task("history", verified=True, costs=[cost, cost])
    failed = CostRecord(
        "failed-query", CostCategory.RETRIEVAL, Decimal("0.01"), "measured"
    )
    adapter.record_task("history", verified=False, costs=[failed])
    metrics = meter.metrics(name="history")
    assert metrics.success_rate == 0.5
    assert metrics.cost_per_successful_task == Decimal("0.02")
    if hasattr(agentmeter.Task, "record_cost"):
        assert metrics.measured_recorded_cost == Decimal("0.02")
        assert metrics.recorded_cost_by_category == {
            "memory.retrieval": Decimal("0.02")
        }
        assert metrics.average_tool_calls == 0
    else:
        assert metrics.tool_cost == Decimal("0.02")
        assert metrics.average_tool_calls == 1


def test_longmemeval_adapter_keeps_gold_out_of_events(tmp_path):
    import json

    from benchmarks.longmemeval import iter_cases

    path = tmp_path / "case.json"
    path.write_text(
        json.dumps(
            [
                {
                    "question_id": "question",
                    "question": "What happened?",
                    "answer": "gold answer",
                    "haystack_dates": ["2023/04/10 (Mon) 17:50"],
                    "haystack_session_ids": ["session"],
                    "haystack_sessions": [
                        [
                            {
                                "role": "user",
                                "content": "observed detail",
                                "has_answer": True,
                            },
                            {"role": "assistant", "content": "acknowledgment"},
                        ]
                    ],
                    "answer_session_ids": ["session"],
                }
            ]
        )
    )
    case = next(iter_cases(path))
    assert case.answer == "gold answer"
    assert case.events[0].payload == {"content": "observed detail"}
    assert case.events[1].causation_id == case.events[0].event_id
    assert case.session_recall(["session", "distractor"]) == 1
    assert case.session_recall([]) == 0
