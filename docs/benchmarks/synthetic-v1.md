# Synthetic comparison

Three trials on Apple silicon with Python 3.13 and local SQLite used the ten
synthetic-v1 scenarios. Each strategy received the same task definitions and
result limits.

| Strategy | Verified per trial | Success-rate variance |
| --- | ---: | ---: |
| Semantic | 9 of 10 | 0 |
| Event history | 10 of 10 | 0 |
| Hybrid | 10 of 10 | 0 |

The semantic strategy missed the fixture that intentionally drops a paint
batch identifier during consolidation. Both strategies with original history
retrieved that identifier. The result verifies that this benchmark can expose
loss from the configured consolidation. It does not establish comparative
performance on external datasets or inference models.

The run also produced separate estimated preparation and query cost fields
using a user-supplied simulation rate of USD 0.0001 per wall-clock second.
These estimates use the runner's elapsed time and do not represent actual
billed costs. Re-run the command to obtain estimates for the current host.
