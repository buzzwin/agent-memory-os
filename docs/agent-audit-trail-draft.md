# Agent Audit Trail records

The journal can also keep records in the format of
[draft-sharif-agent-audit-trail-09](https://datatracker.ietf.org/doc/html/draft-sharif-agent-audit-trail-09),
so that other software can check them.

The draft is one author's proposal to the IETF. It is not a standard, it can
change, and this revision expires in April 2027. Treat this feature as
experimental.

## Turn it on

```python
from agent_memory_sdk.events import (
    AATProfile, AuditTrail, Principal, SigningKey, SQLiteEventJournal,
)

journal = SQLiteEventJournal(
    "journal.sqlite", tenant_id="shop", agent_id="support",
    signer=SigningKey.load("signing.pem"),
    aat=AATProfile(
        agent_uri="urn:agent:support.shop.example",
        agent_version="1.4.0",
        principal=Principal("organization", "urn:org:shop.example"),
        safe_tools=("lookup_order",),
    ),
)
trail = AuditTrail(journal)
# ... run the agent as described in the audit trail guide ...
trail.end_session()
```

Nothing else changes in how you record. `principal` says who the agent acts for.
It can be a function that takes an event, for an agent that serves many people.
Use roles or pseudonyms, not names.

Call `end_session` when a session is over, with the session's ID if you did not
use the trail's own. Without it, a check cannot tell whether the newest records
are missing. If the session goes on later, a new chain begins.

Turning this on upgrades the journal. Stop every other process that uses it
first. SDK 2.3.0 and earlier cannot open it afterwards. Journals that never turn
it on are not affected. Events saved before you turned it on get no records.

## Export and check

```sh
agent-memory-audit aat-export --journal journal.sqlite --tenant shop --agent support -o records
agent-memory-audit aat-verify records/*.jsonl --trusted-key signing.pem.pub
```

There is one file per session. `aat-verify` also reads files from other
software, signed with Ed25519 or ES256. It exits with 0 when every session is
unbroken, 1 when one is not and 2 when it could not check.

## What is in a record

Records hold hashes of inputs, answers and tool parameters, never the content.
They do name tools, models, policies and error types. A record has the same ID as
its journal event, so you can look up the content.

Hashes of short or predictable values can be guessed. Reviewers appear as a hash
of their name, which is also easy to guess from a staff list.

| Journal event | Record |
| --- | --- |
| Model input | `decision`, before the action |
| Answer | `decision` |
| Tool call | `tool_call`, before the action |
| Tool result | `tool_response`, or `error` if its call is not known |
| Policy check | `decision`: approve, reject or review |
| Review | `decision` with `human_override` |
| Error | `error` |
| Handoff | `decision` of type `route` |

A failed policy check is recorded as `reject`, not as a denied action, because
the trail does not know whether your code stopped the agent.

## Removing content

`redact_event` replaces the record with a tombstone, signed by the key of the
journal handle that removed it. The draft advises against using the agent's own
key, so open a separate handle with `may_redact=True` and another `signer`. Then
pass both public keys to `aat-verify`. Files you exported earlier are not
affected.

## What is not covered

- **A separate recorder.** The draft wants one, in another process, for payments,
  deletions and other consequential actions. This library runs inside the agent,
  so it records at level L0, or L1 with a signer. Every tool you do not list in
  `safe_tools` is marked as downgraded, as the draft requires.
- **Content in a separate system.** The draft asks for this. The journal's content
  and these records are in the same database. Exported files hold only records.
- **Approval before a high-risk action.** A tool call is recorded before it runs
  when the agent library reports it in time. `trail.record()` writes afterwards.
  Neither shows that anyone approved the action.
- **Delegation and escalation records.** Handoffs do not say enough for one.
- **Optional parts.** Heartbeats, Merkle batches, external timestamps, platform
  attestation, ML-DSA-65 signatures, decision reproducibility, and Syslog and CSV
  export. `aat-verify` says so when a file has a part that it did not check.
- **Your duties.** Synchronizing clocks, keeping records long enough, alerting on
  broken chains and answering erasure requests are up to you.

These records do not make a system compliant with any law.
