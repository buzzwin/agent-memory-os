# Audit trail

Record what an agent was given, what it did and who checked it, in a form that
shows whether anyone changed the records later.

```sh
python -m pip install 'agentic-memory-os[audit]'
```

The `audit` extra adds the `cryptography` package, which signs the records.
Recording and checking for edits work without it.

## Record

```python
from agent_memory_sdk.events import AuditTrail, SQLiteEventJournal

journal = SQLiteEventJournal("journal.sqlite", tenant_id="shop", agent_id="support")
trail = AuditTrail(journal)
```

**OpenAI.** `audit_openai` returns a copy of your client that records each
`chat.completions` and `responses` call, streamed or not. The original client
records nothing, so use the copy everywhere.

```python
from agent_memory_sdk import audit_openai

client = audit_openai(OpenAI(), trail)
```

**LangChain and LangGraph.** The handler records model calls, tool calls and
errors. It uses the graph's `thread_id` as the session. Async agents need
Python 3.11 or later: on 3.10 LangChain does not report their model calls, so
strict mode refuses to run them.

```python
from agent_memory_sdk import AuditCallbackHandler

agent.invoke(inputs, config={"callbacks": [AuditCallbackHandler(trail)]})
```

**OpenAI Agents SDK.** The hooks record model calls, tool calls and handoffs. An
agent used as a tool runs on its own, so pass them to `as_tool(hooks=...)` too.

```python
from agent_memory_sdk import AuditRunHooks

result = await Runner.run(agent, "Refund order 1042", hooks=AuditRunHooks(trail))
```

**Claude Agent SDK.** `add_to` records messages, tool calls and answers. `watch`
adds the models, token counts, cost and refused tools, and raises if a step could
not be saved. Without `watch`, strict mode stops the agent but raises nothing.
Older versions of Claude Code may take a few more turns first, with every tool
refused.

```python
from agent_memory_sdk import ClaudeAgentAudit

audit = ClaudeAgentAudit(trail)
options = audit.add_to(ClaudeAgentOptions(system_prompt="Be brief."))
async for message in audit.watch(query(prompt="Refund order 1042", options=options)):
    ...
```

Claude Code makes the model calls itself, so the trail has the user's message but
not the system prompt or anything else Claude Code adds to it.

**CrewAI.** `audit_crew` changes the crew you pass in and returns it. Call it once,
after the crew is built. It covers the models and tools of every agent, the
manager and the planner.

```python
from agent_memory_sdk import audit_crew

crew = audit_crew(Crew(agents=[...], tasks=[...]), trail)
crew.kickoff()
```

**Anything else.** Record a finished interaction yourself:

```python
from agent_memory_sdk.events import PolicyCheck, ToolCall

run = trail.record(
    input="Refund order 1042",
    output="Done",
    model="my-model",
    tool_calls=[ToolCall("send_refund", {"order": 1042}, "sent")],
    policy_checks=[PolicyCheck("refund window", "pass")],
)
trail.review(run.last_event_id, reviewer="Dana", decision="approved")
```

Decisions are `approved`, `rejected` or `changed`. Put several calls in one
`with trail.run():` block to link them. `journal.trace_causation(event_id)`
follows an answer back to what caused it.

## Find the LangSmith trace

If you also trace your agents with [LangSmith](https://docs.langchain.com/langsmith),
each step is saved with the ID of the trace it ran in. There is nothing to set up.
The report shows the ID under each run, and events have it in their metadata:

```python
from langsmith import Client

trace_id = event.metadata["langsmith_trace_id"]
print(Client().read_run(trace_id).url)
```

This covers LangChain and LangGraph with `LANGSMITH_TRACING=true`, LangSmith's own
integration for the OpenAI Agents SDK, and anything that runs inside a
`@traceable` function. A review gets the trace of the answer it is about.

Only the ID is shared between the two. The trail sends nothing to LangSmith, and
its masks do not change what LangSmith receives. LangSmith deletes traces when
their retention period ends, and may skip some if you turned on sampling, so an ID
can outlive its trace.

## Choose what is kept

| Setting | Effect |
| --- | --- |
| `mode="strict"` (default) | A step that cannot be saved raises an error. A model is not called if its input could not be saved. |
| `mode="permissive"` | The failure is logged and passed to `on_error`, and the agent carries on. |
| `masks=COMMON_MASKS` | Replaces emails, card numbers, US social security numbers, international phone numbers, API keys and tokens before saving. |
| `store_input=False` | Saves the size and SHA-256 hash of the input instead of the input. |

Masking is off unless you turn it on. It finds common formats and misses names,
addresses and anything unusual. Add your own with `Mask("name", r"pattern")`.
The hash of a short or predictable input can be guessed.

Values too long for one event are shortened to their start and end, with their
size and hash.

## Sign and check

```sh
agent-memory-audit keygen signing.pem
agent-memory-audit export --journal journal.sqlite --tenant shop --agent support -o audit.jsonl
agent-memory-audit verify audit.jsonl --trusted-key signing.pem.pub --html report.html
```

Pass the key when opening the journal so that new entries are signed:

```python
from agent_memory_sdk.events import SigningKey

journal = SQLiteEventJournal(
    "journal.sqlite", tenant_id="shop", agent_id="support",
    signer=SigningKey.load("signing.pem"),
)
```

For PostgreSQL, set `AGENT_MEMORY_JOURNAL_DSN` and leave out `--journal`. After
changing keys, repeat `--trusted-key` for each one. `verify` needs only the
exported file and the public key, works offline, and exits with 0 when the
records are unbroken, 1 when they are not and 2 when it could not check.
`--json` writes the same result for other programs.

An export contains everything the journal does. Treat it as sensitive.

## What a check shows

| Result | Meaning |
| --- | --- |
| `signed` | Nothing was changed, dropped or reordered, and every entry was signed with a key you trust. |
| `intact` | The entries follow each other, but signatures were not checked. Someone able to rewrite every entry could have rebuilt the chain. |
| `broken` | At least one record does not match what was written. |
| `empty` | Nothing is covered by the chain. |

It does not show:

- **That the newest entries are all there.** Keep `str(journal.checkpoint())`
  somewhere the journal's administrators cannot change, and pass it to
  `verify --checkpoint`.
- **That the agent recorded the truth.** Whoever holds the signing key can sign
  anything. Keep it away from people who can edit the database.
- **The exact time.** Times come from the computer's clock. The check points out
  when it went backwards.
- **Anything about older events.** Events saved before the journal had a chain
  are counted and reported as not covered.

This helps with record keeping. It does not make a system compliant with any law.

## Records other software can check

The journal can also keep records in the format of an IETF Internet-Draft. See
[Agent Audit Trail records](agent-audit-trail-draft.md).

## Removing content

`redact_event` deletes an event's content and the random salt behind its hash.
The entry stays, along with who removed the content and why, so the chain still
checks out. Copies you exported earlier are not affected.

## Upgrading a journal

Opening a journal from 2.1.0 or earlier adds the new tables. Stop older versions
first: they cannot open the upgraded journal, and events written by one that is
still running are reported as outside the chain.
