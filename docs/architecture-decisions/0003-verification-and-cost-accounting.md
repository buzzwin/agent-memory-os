# 0003 Verify outcomes and account for each cost once

The synthetic benchmark compares deterministic outcomes and reports variance
across independent trials. It stores raw per-task metrics so later plots and
comparisons can be reproduced. A wall-clock price, when supplied, is an
estimate. No price is inferred from runtime alone.

An expense is recorded once with a stable measurement ID in one category.
Unpriced work remains unknown. The primary denominator is verified task
successes. All preparation and execution charges contribute to the numerator,
including charges on failed attempts. Benchmark preparation is allocated
across the tasks in the trial. AgentMeter receives query-side charges and the
verified attempt outcome through its public SDK, while the benchmark calculates
the full preparation-inclusive metric locally.
