"""Why did my agent do that? Run with python -m examples.audit_trail_demo

A support agent refunds an order. The demo records each step, has a person
review the answer, traces the refund back to its cause, removes a customer's
message, then edits the saved file to show that the check notices.

It needs the audit extra and no API key: the agent's steps are scripted.
"""

from pathlib import Path
import sys

from agent_memory_sdk.events import (
    COMMON_MASKS,
    AuditTrail,
    PolicyCheck,
    SigningKey,
    SQLiteEventJournal,
    ToolCall,
    export_journal,
)
from agent_memory_sdk.events.cli import main as audit_command


def main(directory="audit-demo"):
    folder = Path(directory)
    folder.mkdir()
    key = SigningKey.generate()
    key.verify_key.save(folder / "public.pem")
    journal = SQLiteEventJournal(
        folder / "journal.sqlite",
        tenant_id="shop",
        agent_id="support",
        may_redact=True,
        signer=key,
    )
    trail = AuditTrail(journal, masks=COMMON_MASKS)

    run = trail.record(
        input="My order 1042 arrived broken. Write to me at ana@example.com",
        output="I have refunded your order in full: 480 euros.",
        model="demo-model",
        tool_calls=[
            ToolCall("find_order", {"order": 1042}, {"total": 480, "days_ago": 95}),
            ToolCall("send_refund", {"order": 1042, "amount": 480}, "sent"),
        ],
        policy_checks=[
            PolicyCheck("refund window", "fail", "95 days old; the limit is 30")
        ],
    )
    trail.review(
        run.last_event_id,
        reviewer="Dana",
        decision="rejected",
        note="The policy check failed, but the refund was sent before it ran.",
    )

    print("Why was this refund sent? From the answer back to the cause:")
    for event in journal.trace_causation(run.last_event_id):
        print(f"  {event.event_type}: {event.payload}")

    journal.redact_event(run.event_ids[0], actor="dana", reason="customer-request")
    export = folder / "audit.jsonl"
    export_journal(journal, export)
    check = ["verify", str(export), "--trusted-key", str(folder / "public.pem")]
    print("\nThe customer's message was removed. The records still check out:")
    audit_command([*check, "--html", str(folder / "report.html")])

    changed = folder / "changed.jsonl"
    changed.write_text(
        export.read_text(encoding="utf-8").replace("95 days old", "12 days old"),
        encoding="utf-8",
    )
    check[1] = str(changed)
    print("\nSomeone edits the file to hide the late refund:")
    audit_command([*check, "--html", str(folder / "changed.html")])
    print(f"\nOpen {folder / 'report.html'} and {folder / 'changed.html'}")


if __name__ == "__main__":
    main(*sys.argv[1:2])
