# Compare memory strategies

From the repository root, run:

```sh
python -m benchmarks.run --trials 3
python -m benchmarks.run --trials 3 --estimated-usd-per-second 0.0001
```

The script uses identical synthetic event inputs and tasks for all three
strategies, a fresh SQLite database for each strategy and trial, a shared
five-item retrieval limit, an 8 KiB UTF-8 context budget, and a deterministic
verifier. Trial order rotates. Every result includes raw observations,
population variance, preparation times, storage bytes, and the runtime
environment. Context is reported in bytes because this fixture uses no
tokenizer or inference model.

The semantic and hybrid strategies share a deterministic consolidation
function that keeps the latest revision of each topic. One fixture deliberately
omits a detail during consolidation. The event strategy indexes the original
records. These fixtures exercise changes across sessions, corrections,
and provenance. They do not test an LLM's ability to plan a multi-step
investigation or compare model versions.

The optional USD rate converts wall time to an estimated cost. Use no rate
when the deployment lacks a supported estimate. Preparation and query
charges are reported separately. The cost per verified task includes both
and includes query charges on failed attempts. Storage is measured in bytes
and is unpriced in this runner. Use `CostLedger` to report additional billed
or estimated categories in application experiments.

To export query-only task outcomes and cost to AgentMeter, pass
`AgentMeterTelemetry(AgentMeter(currency="USD"))` to
`compare_memory_strategies` with an explicit rate. The adapter uses
AgentMeter's native cost events when available, preserving category,
measurement ID, and whether each charge was measured or estimated. With
AgentMeter 0.1, memory charges use tool events with the category and basis
in their names. Preparation
cost remains in the benchmark report. AgentMeter can be installed separately
from its source checkout.

See the [first synthetic run](synthetic-v1.md) for the observed results.

The [LongMemEval V1 format](https://github.com/xiaowu0162/LongMemEval#-dataset-format)
is supported by `benchmarks.longmemeval.iter_cases`. Pass a local copy of the
published JSON. For each case, ingest its events into a separate journal
scope. The adapter exposes the question, answer and session-recall calculation
separately from the events. Dataset times have no UTC offset, so the adapter
interprets them as UTC for reproducible ordering. This provides an input
adapter and recall metric. The model-free synthetic runner does not score
LongMemEval question answering.
