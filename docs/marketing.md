# Marketing plan and messages

For Agent Memory OS 2.3.0. This file is in a public repository. Keep names of
prospects, their replies and prices somewhere private.

## Position

**When someone asks "why did the agent do that?", you can show them, and show that
nobody edited the record.**

- **For:** teams whose Python agents take actions that a customer, manager or
  auditor may question, such as refunds, claims, account changes and approvals.
- **What it does:** records what the agent was given, what it did and who reviewed
  it, in the team's own database. A check shows whether anyone changed the
  records later.
- **How it fits:** it works next to tracing tools. LangSmith helps a team debug an
  agent. The audit trail helps them answer for it. Each entry carries its LangSmith
  trace ID when tracing is on.
- **Works with:** OpenAI, OpenAI Agents SDK, Claude Agent SDK, LangChain, LangGraph
  and CrewAI.

The SDK stays free and open source. Paid work comes from what teams need around
it. The interviews decide what that is.

## Who to contact first

Look for about 10 teams that match all three:

1. An agent is live, or in a pilot with real users.
2. It acts, and does not only answer questions.
3. Someone outside the engineering team cares what it did.

| Segment | What the agent does | Who to ask for |
| --- | --- | --- |
| Online retail and support | Refunds, credits, cancellations | Head of support engineering |
| Insurance and finance | Claims, disputes, account changes | Engineering lead, risk or compliance |
| Healthcare administration | Scheduling, billing, prior approvals | Product or engineering lead |
| Agencies building agents | Any of these, for clients | Founder or technical lead |

Start with people you already know, then people who have written in public about an
agent they run. Write to one person per company.

## Four-week plan

| Week | Do | Aim for |
| --- | --- | --- |
| 1 | Run one agent with a live model. Pick 10 teams. Send the first messages. Publish the LinkedIn post. | 10 messages sent |
| 2 | Follow up once. Hold calls. Publish the community post. | 4 calls |
| 3 | Show the refund demo to teams that described the problem. Help them connect one agent. | 2 teams trying it |
| 4 | Ask for a paid pilot. Decide what to do next. | 1 paid pilot agreed |

The aims are starting guesses, not forecasts.

**How to decide in week 4**

- Teams describe the problem and agree to pay: build what they asked for.
- They describe the problem but will not pay: ask what they use now and who would
  own the budget. Change the offer before writing more code.
- They do not have the problem: try another segment before adding features.

## Messages

Replace everything in [brackets]. Write the first line yourself each time. If you
cannot say why you picked this person, pick someone else.

### First email

> **Subject:** How do you explain what your agent did?
>
> Hi [name],
>
> I saw [the specific thing: their post, talk or product page about the agent].
>
> When a customer or manager asks why it [refunded an order / closed a claim], how
> do you work out the answer today?
>
> I build an open-source tool that records an agent's steps and shows whether
> anyone edited the records later. I'm trying to learn how teams handle this
> before I build more.
>
> Could I ask you about it for 20 minutes next week? It's not a sales call. If you
> don't have this problem, a one-line reply saying so helps me too.
>
> [your name]

### Short direct message

> Hi [name], I saw [the specific thing]. When someone asks why your agent did
> something, how do you find the answer today? I build an open-source audit trail
> for agents and I'm trying to learn how teams handle this. Open to a 20-minute
> chat?

### Follow-up, once, after five working days

> Hi [name], one more try, then I'll leave you alone.
>
> Here is the kind of case I mean: an agent refunds an order that is 95 days old
> when the limit is 30. Weeks later someone asks why. Could your team show what the
> agent saw, and that the record is the original?
>
> If that has come up, I'd like to hear how you dealt with it. If someone else
> looks after this, who should I ask?

### After a call

> Hi [name], thanks for your time. What I took away:
>
> - [the problem in their words]
> - [what they do today]
> - [what they would need]
>
> Did I get anything wrong? [If they asked to see it: here is the demo and the
> guide: https://github.com/buzzwin/agent-memory-os/blob/main/docs/audit-trail.md]

### Paid pilot

Send this only to teams that described the problem themselves.

> Hi [name], you said [their problem, in their words]. I'd like to fix that with
> you for one agent over four weeks.
>
> - **I do:** connect the audit trail to [agent], in your own environment, and set
>   up the report your [support / risk] team needs.
> - **You do:** give me one engineer for about [2] hours a week and one person who
>   will read the reports.
> - **It worked if:** [name of reviewer] can answer "why did it do that?" for any
>   case in under [5] minutes, without an engineer.
> - **Price:** [amount], paid at the start.
>
> The software stays open source, and your records stay in your database. Shall we
> start on [date]?

## Interview questions

Ask about what happened, not what they think of the idea. Show the demo only at
the end.

1. What does your agent do without a person approving it?
2. When did someone last question something it did? What happened next?
3. How did you find out what it had seen and done? How long did that take?
4. Who asked, and what did they accept as an answer?
5. Has anyone asked you to prove the records were not changed?
6. What do you use for this today, and what does it cost you?
7. If you fixed this, whose budget would it come from?

**Strong signs:** a recent incident, a manual process they dislike, a customer
contract that asks for records, or an offer to introduce the person with the
budget. **Weak signs:** "interesting", "send me the link" and feature ideas with
no story behind them.

## Show the demo

It needs no API key and takes about five minutes to present.

```sh
git clone https://github.com/buzzwin/agent-memory-os
cd agent-memory-os
python -m pip install -e '.[audit]'
python -m examples.audit_trail_demo demo
```

1. Ask how they would investigate a refund that broke the rules.
2. Open `demo/report.html`. Show what the agent was given, what it did and that a
   reviewer rejected it.
3. Open `demo/changed.html`, where someone changed "95 days" to "12 days". It is marked
   as broken and points to the edited entry.
4. Ask who in their company would want to see this, then stop talking.

## Public posts

### LinkedIn

> An agent refunds an order that is 95 days old. The limit is 30.
>
> Three weeks later, someone asks why.
>
> Can you show what the agent saw? Can you show that nobody has edited the record
> since?
>
> That's what I've been building into Agent Memory OS, my open-source Python SDK:
>
> • Records what an agent was given, what it did and who reviewed it
> • Keeps the records in your own database
> • Shows if an entry was changed, and which one
> • By default, stops the agent if a step can't be saved
>
> Version 2.3.0 works with OpenAI, the OpenAI Agents SDK, the Claude Agent SDK,
> LangChain, LangGraph and CrewAI. If you use LangSmith, each entry also keeps its
> trace ID.
>
> It can't prove the agent recorded the truth. It shows whether the record changed
> afterwards.
>
> If you run an agent that takes real actions: how do you answer "why did it do
> that?" today?
>
> github.com/buzzwin/agent-memory-os
>
> #AIAgents #OpenSource #Python

### Developer communities

Read each community's rules on self-promotion first, and stay to answer questions.

> **Title:** Show HN: An audit trail for Python AI agents that shows if records
> were edited
>
> I built this because agent logs are easy to change, and hard to follow back from
> an answer to what caused it.
>
> It records model calls, tool calls and human reviews to SQLite or PostgreSQL.
> Entries are linked in a hash chain and can be signed with an Ed25519 key. You can
> export them and check them offline.
>
> You can delete an event's content, for example for a privacy request, and the
> chain still checks out.
>
> Limits: it can't show that the agent recorded the truth, and whoever holds the
> signing key can sign anything. To notice missing entries at the end, you need to
> keep a checkpoint somewhere else. The guide covers these.
>
> I'd like to know what would make you trust, or not trust, a record like this.
>
> https://github.com/buzzwin/agent-memory-os

## Answers to common questions

| They say | You say |
| --- | --- |
| "We already use LangSmith." | Keep it. It helps you debug. This keeps a record in your own database and shows if it was edited. Entries carry the trace ID, so you can move from one to the other. |
| "We have logs." | Could someone with database access change one without you noticing? If that doesn't matter to you, logs may be enough. |
| "Does this make us compliant?" | No. It helps with keeping records. Your legal or compliance team decides what a rule needs. |
| "Does our data leave our systems?" | The audit trail writes only to your database. Your model provider and any tracing tool still get what you send them. |
| "Will it slow the agent down?" | Each step is written to your database before the agent goes on. Measure it on your own setup. |
| "What if saving fails?" | By default the agent stops. You can choose to log the failure and carry on. |
| "Do you support TypeScript?" | Not today. It is Python only. |

## What not to claim

- That it makes anyone compliant with a law or standard.
- That records cannot be changed. Changes can be detected, not prevented.
- That it proves the agent told the truth.
- That masking finds all personal data. It is off by default and finds common
  formats only.
- Customers, usage numbers or results you do not have.

## Before the first message goes out

- [ ] Run one agent with a live model and check its report. Tests so far use
      scripted replies.
- [ ] If you mention LangSmith, check the trace link with a real account.
- [ ] Run the demo on the computer you will present from.
- [ ] Set up a private place for notes on prospects and calls.
