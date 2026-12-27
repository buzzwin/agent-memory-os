"""Agent Audit Trail records, following draft-sharif-agent-audit-trail-09."""

import base64
import hashlib
import json
import math
import struct
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from agent_memory_sdk.events import (
    AATProfile,
    AuditTrail,
    PolicyCheck,
    Principal,
    SQLiteEventJournal,
    ToolCall,
    export_aat,
    read_aat,
    verify_aat,
)
from agent_memory_sdk.events.aat import record_hash, signed_digest
from agent_memory_sdk.events.chain import Checkpoint
from agent_memory_sdk.events.cli import main
from agent_memory_sdk.events.jcs import canonical
from tests.test_events import draft

pytest.importorskip("cryptography")
from cryptography.hazmat.primitives import hashes, serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import ec, utils  # noqa: E402

from agent_memory_sdk.events import SigningKey  # noqa: E402
from agent_memory_sdk.events.signing import ES256Key, _thumbprint  # noqa: E402
from tests.test_audit_chain import messages, open_journal, tamper  # noqa: E402,F401

PROFILE = AATProfile(
    agent_uri="urn:agent:support.shop.example",
    agent_version="1.4.0",
    principal=Principal("organization", "urn:org:shop.example"),
    safe_tools=("lookup",),
)
SECRET = "Refund Dana Smith, card 4111"


def session(journal, close=True):
    trail = AuditTrail(journal, session_id="chat-1")
    run = trail.record(
        input=SECRET,
        output="Refunded Dana Smith",
        model="my-model",
        tool_calls=[
            ToolCall("lookup", {"order": SECRET}, SECRET),
            ToolCall("send_refund", {"order": 1042}, None, "timeout", 12.5),
        ],
        policy_checks=[PolicyCheck("refund window", "fail", SECRET)],
    )
    trail.review(run.last_event_id, reviewer="Dana", decision="approved", note=SECRET)
    if close:
        assert trail.end_session()
    return run


def records_of(journal, index=-1):
    return journal.aat_records(journal.aat_sessions()[index])


def rechain(records, start=0):
    """Rebuild hashes, as someone without the key could."""
    for before, after in zip(records[start:], records[start + 1 :]):
        after["prev_hash"] = record_hash(before)
    if records[-1]["action_detail"].get("event") == "session_end":
        digests = [bytes.fromhex(item["prev_hash"]) for item in records[1:-1]]
        digests.append(bytes.fromhex(records[-1]["prev_hash"]))
        joined = hashlib.sha256(b"".join(digests)).hexdigest()
        records[-1]["action_detail"]["session_hash"] = joined


# RFC 8785, appendix B.
@pytest.mark.parametrize(
    "bits, text",
    [
        ("0000000000000000", "0"),
        ("8000000000000000", "0"),
        ("0000000000000001", "5e-324"),
        ("8000000000000001", "-5e-324"),
        ("7fefffffffffffff", "1.7976931348623157e+308"),
        ("4340000000000000", "9007199254740992"),
        ("4430000000000000", "295147905179352830000"),
        ("44b52d02c7e14af5", "9.999999999999997e+22"),
        ("44b52d02c7e14af6", "1e+23"),
        ("44b52d02c7e14af7", "1.0000000000000001e+23"),
        ("444b1ae4d6e2ef4e", "999999999999999700000"),
        ("444b1ae4d6e2ef4f", "999999999999999900000"),
        ("444b1ae4d6e2ef50", "1e+21"),
        ("3eb0c6f7a0b5ed8c", "9.999999999999997e-7"),
        ("3eb0c6f7a0b5ed8d", "0.000001"),
        ("41b3de4355555553", "333333333.3333332"),
        ("becbf647612f3696", "-0.0000033333333333333333"),
        ("43143ff3c1cb0959", "1424953923781206.2"),
    ],
)
def test_numbers_are_written_as_the_rfc_shows(bits, text):
    assert canonical(struct.unpack(">d", bytes.fromhex(bits))[0]).decode() == text


def test_canonical_json_orders_names_and_escapes_as_the_rfc_shows():
    value = {
        "\u20ac": "Euro Sign",
        "\r": "Carriage Return",
        "\ufb33": "Hebrew Letter Dalet With Dagesh",
        "1": "One",
        "\U0001f600": "Emoji",
        "\u0080": "Control",
        "\u00f6": "Latin Small Letter O With Diaeresis",
    }
    assert list(json.loads(canonical(value))) == [
        "\r",
        "1",
        "\u0080",
        "\u00f6",
        "\u20ac",
        "\U0001f600",
        "\ufb33",
    ]
    text = canonical({"string": '\u20ac$\u000f\nA\'B"\\\\"/', "literals": [None, True]})
    assert text.decode() == (
        '{"literals":[null,true],"string":"\u20ac$\\u000f\\nA\'B\\"\\\\\\\\\\"/"}'
    )
    for bad in (math.nan, math.inf, 10**400):
        with pytest.raises(ValueError):
            canonical(bad)


def test_key_names_follow_rfc_7638_and_8037():
    # The example key of RFC 8037, appendix A.3.
    assert (
        _thumbprint(
            crv="Ed25519",
            kty="OKP",
            x="11qYAYKxCrfVS_7TyWQHOg7hcvPapiMlrwIaaPcHURo",
        )
        == "kPrK_qmxVWaYVA9wwBF6Iuo3vVzz7TxHCTwXBygrS4k"
    )


def test_a_session_is_recorded_as_the_draft_says(open_journal):  # noqa: F811
    key = SigningKey.generate()
    journal = open_journal(aat=PROFILE, signer=key)
    run = session(journal)
    records = records_of(journal)

    report = verify_aat(records, trusted_keys=[key.verify_key])
    assert (report.verdict, report.complete) == ("signed", True)
    assert report.warnings == []
    assert report.signed == len(records) == 10
    assert [r["action_type"] for r in records] == [
        "lifecycle",
        "decision",
        "tool_call",
        "tool_response",
        "tool_call",
        "tool_response",
        "decision",
        "decision",
        "decision",
        "lifecycle",
    ]
    # Everything can be found again in the journal, and none of it is here.
    assert [r["record_id"] for r in records[1:8]] == run.event_ids[:7]
    assert "Dana" not in json.dumps(records) and "4111" not in json.dumps(records)
    lookup, answer, refund, late = records[2:6]
    assert lookup["record_phase"] == "pre_execution"
    assert answer["action_detail"]["parent_call_id"] == lookup["record_id"]
    assert late["outcome"] == "timeout" and late["latency_ms"] == 12.5
    # Only the tool named as safe is not marked as downgraded.
    assert "trust_assignment" not in lookup
    assert refund["trust_assignment"]["downgraded"] is True
    # A failed check says so, without claiming that it stopped the agent.
    assert records[6]["action_detail"]["decision_type"] == "reject"
    assert records[6]["outcome"] == "success"
    assert {r["trust_level"] for r in records} == {"L1"}
    assert journal.verify_chain(trusted_keys=[key.verify_key]).verdict == "signed"


def test_the_records_check_out_without_our_code(tmp_path):
    key = SigningKey.generate()
    journal = SQLiteEventJournal(
        tmp_path / "j", tenant_id="t", agent_id="a", aat=PROFILE, signer=key
    )
    session(journal)
    public = key.verify_key._key

    def plain(value):  # enough of RFC 8785 for these records
        return json.dumps(
            value, sort_keys=True, separators=(",", ":"), ensure_ascii=False
        ).encode()

    before, joined = None, b""
    for record in records_of(journal):
        if before is not None:
            assert record["prev_hash"] == hashlib.sha256(plain(before)).hexdigest()
            joined += bytes.fromhex(record["prev_hash"])
        unsigned = {k: v for k, v in record.items() if k != "signature"}
        signature = base64.urlsafe_b64decode(record["signature"] + "==")
        public.verify(signature, hashlib.sha256(plain(unsigned)).digest())
        before = record
    assert before["action_detail"]["session_hash"] == hashlib.sha256(joined).hexdigest()


def test_an_open_session_is_never_reported_as_complete(open_journal):  # noqa: F811
    journal = open_journal(aat=PROFILE)
    session(journal, close=False)
    report = verify_aat(records_of(journal))
    assert (report.verdict, report.complete) == ("intact", False)
    cut = records_of(journal)[:-2]
    assert verify_aat(cut).verdict == "intact"
    assert not verify_aat(cut).complete
    assert "stop before your checkpoint" in messages(
        verify_aat(cut, checkpoint=report.head)
    )
    assert verify_aat(records_of(journal), checkpoint=report.head).intact
    wrong = Checkpoint(2, "0" * 64)
    assert "checkpoint" in messages(verify_aat(records_of(journal), checkpoint=wrong))


def test_a_closed_session_continues_in_a_new_chain(open_journal):  # noqa: F811
    journal = open_journal(aat=PROFILE)
    session(journal)
    assert journal.close_aat_session("chat-1") is False
    assert journal.close_aat_session("never used") is False
    session(journal)
    first, second = journal.aat_sessions("chat-1")
    assert (first.generation, second.generation) == (1, 2)
    assert first.aat_session_id != second.aat_session_id
    for found in (first, second):
        assert found.closed and verify_aat(journal.aat_records(found)).complete


CHANGES = {
    "edit": lambda r: r[3].update(outcome="failure"),
    "drop": lambda r: r.pop(3),
    "swap": lambda r: r.insert(3, r.pop(4)),
    "repeat": lambda r: r.insert(3, dict(r[3])),
    "first": lambda r: r.pop(0),
    "last": lambda r: r[-1]["action_detail"].update(record_count=3),
}


@pytest.mark.parametrize("name", CHANGES)
def test_changes_are_found(tmp_path, name):
    journal = SQLiteEventJournal(
        tmp_path / "j", tenant_id="t", agent_id="a", aat=PROFILE
    )
    session(journal)
    records = records_of(journal)
    CHANGES[name](records)
    assert verify_aat(records).verdict == "broken"


def test_only_a_trusted_key_rules_out_a_rebuilt_chain(tmp_path):
    key, other = SigningKey.generate(), SigningKey.generate()
    journal = SQLiteEventJournal(
        tmp_path / "j", tenant_id="t", agent_id="a", aat=PROFILE, signer=key
    )
    session(journal)
    records = records_of(journal)
    records[4]["action_detail"]["tool_name"] = "lookup"
    rechain(records)
    assert verify_aat(records).verdict == "intact"
    report = verify_aat(records, trusted_keys=[key.verify_key])
    assert "signature does not match" in messages(report)
    assert "did not list" in messages(
        verify_aat(records_of(journal), trusted_keys=[other.verify_key])
    )
    unsigned = records_of(journal)
    del unsigned[4]["signature"]
    rechain(unsigned)
    assert "not signed" in messages(verify_aat(unsigned, trusted_keys=[key.verify_key]))


BROKEN_RULES = {
    "phase": (6, {"outcome": "denied"}, "before the action"),
    "record id": (3, {"record_id": "7"}, "UUID"),
    "agent": (3, {"agent_id": "support"}, "URI"),
    "version": (3, {"agent_version": "1.4"}, "semantic version"),
    "level": (3, {"trust_level": "L9"}, "trust_level"),
    "type": (3, {"action_type": "guess"}, "action_type"),
    "type list": (3, {"action_type": []}, "action_type"),
    "detail": (3, {"action_detail": {"tool_name": "x"}}, "parent_call_id"),
    "no detail": (3, {"action_detail": None}, "action_detail"),
    "principal": (3, {"principal": {"principal_type": "human"}}, "principal"),
    "nonce": (3, {"nonce": "abc"}, "nonce"),
    "time": (3, {"timestamp": "2026-03-29T14:30:00"}, "UTC offset"),
    "back in time": (3, {"timestamp": "2020-01-01T00:00:00Z"}, "older"),
    "sequence": (3, {"sequence_number": 9}, "sequence number"),
    "recorder": (3, {"recording_component": "urn:x:y"}, "separate recorder"),
    "size": (3, {"note": "x" * 300_000}, "256 KB"),
    "session": (3, {"session_id": str(uuid4())}, "another session"),
    "start": (0, {"record_phase": "post_execution"}, "begin"),
    "tail": (3, {"prior_generation_tail": {}}, "continue an earlier"),
}


@pytest.mark.parametrize("name", BROKEN_RULES)
def test_the_drafts_rules_are_checked(tmp_path, name):
    at, change, message = BROKEN_RULES[name]
    journal = SQLiteEventJournal(
        tmp_path / "j", tenant_id="t", agent_id="a", aat=PROFILE
    )
    session(journal)
    records = records_of(journal)
    records[at].update(change)
    rechain(records)
    assert message in messages(verify_aat(records))


def test_a_removed_event_leaves_a_signed_tombstone(open_journal):  # noqa: F811
    key, officer = SigningKey.generate(), SigningKey.generate()
    journal = open_journal(aat=PROFILE, signer=key)
    run = session(journal)
    before = records_of(journal)
    target = run.event_ids[1]

    unsigned = open_journal(may_redact=True)
    with pytest.raises(ValueError, match="signer"):
        unsigned.redact_event(target, actor="dpo", reason="gdpr_art17")
    assert journal.get_event(target) is not None  # nothing was half done

    # A separate key, on a handle that does not write records itself.
    remover = open_journal(may_redact=True, signer=officer)
    assert remover.redact_event(target, actor="dpo", reason="gdpr_art17")
    records = records_of(journal)
    stone = records[2]
    assert stone["action_detail"]["event"] == "record_deleted"
    assert stone["action_detail"]["original_action_type"] == "tool_call"
    assert before[2]["action_detail"]["parameters_hash"] not in json.dumps(records)
    assert stone["signature"] != before[2]["signature"]
    assert [r for r in records if r is not stone] == before[:2] + before[3:]

    keys = [key.verify_key, officer.verify_key]
    report = verify_aat(records, trusted_keys=keys)
    assert (report.verdict, report.complete, report.removed) == ("signed", True, 1)
    assert "did not list" in messages(verify_aat(records, trusted_keys=keys[:1]))
    # A forged removal, and one with the old signature kept.
    for signature in (None, before[2]["signature"]):
        forged = records_of(journal)
        forged[2].pop("signature")
        if signature:
            forged[2]["signature"] = signature
        assert not verify_aat(forged, trusted_keys=keys).intact
    assert "without a signature" in messages(
        verify_aat(
            [
                {k: v for k, v in r.items() if r is not stone or k != "signature"}
                for r in records
            ]
        )
    )


def test_an_unsigned_removal_is_accepted_and_pointed_out(open_journal):  # noqa: F811
    journal = open_journal(aat=PROFILE, may_redact=True)
    run = session(journal, close=False)
    assert journal.redact_event(run.event_ids[0], actor="dpo", reason="asked")
    trail = AuditTrail(journal, session_id="chat-1")
    trail.record(input="next", output="ok", model="m")
    report = verify_aat(records_of(journal))
    assert report.intact and report.removed == 1
    assert "nothing shows by whom" in report.warnings[0].message


def test_stored_records_cannot_be_edited(open_journal):  # noqa: F811
    journal = open_journal(aat=PROFILE)
    session(journal)
    for statement in (
        "UPDATE journal_aat SET record = '{}'",
        "DELETE FROM journal_aat",
    ):
        with pytest.raises(Exception, match="immutable"):
            with journal._transaction(write=True) as connection:
                connection.execute(statement)


def test_an_edit_in_the_database_is_found(tmp_path):
    path = tmp_path / "j"
    journal = SQLiteEventJournal(path, tenant_id="t", agent_id="a", aat=PROFILE)
    session(journal)
    tamper(
        path,
        "UPDATE journal_aat SET record = replace(record, 'send_refund', 'lookup')"
        " WHERE number = 4",
    )
    assert verify_aat(records_of(journal)).verdict == "broken"


def test_events_and_records_are_saved_together(open_journal):  # noqa: F811
    def nobody(event):
        raise LookupError("no principal")

    profile = AATProfile("urn:agent:a", "1.0.0", nobody)
    journal = open_journal(aat=profile)
    with pytest.raises(LookupError):
        journal.append_event(draft("one"))
    assert journal.get_event("one") is None and journal.aat_sessions() == []


def test_a_session_with_records_cannot_go_on_without_them(open_journal):  # noqa: F811
    session(open_journal(aat=PROFILE), close=False)
    plain = open_journal()
    with pytest.raises(ValueError, match="aat="):
        AuditTrail(plain, session_id="chat-1").record(input=1, output=2, model="m")
    # Other sessions are free to have none.
    AuditTrail(plain, session_id="other").record(input=1, output=2, model="m")
    assert [s.session_id for s in plain.aat_sessions()] == ["chat-1"]


def test_principals_can_differ_and_late_events_keep_their_time(tmp_path):
    def principal(event):
        return Principal("human", f"urn:user:{event.payload['user']}")

    journal = SQLiteEventJournal(
        tmp_path / "j",
        tenant_id="t",
        agent_id="a",
        aat=AATProfile("urn:agent:a", "1.0.0", principal),
    )
    now = datetime.now(timezone.utc)
    for number, (user, moment) in enumerate(
        [("ann", now), ("bob", now - timedelta(hours=1))]
    ):
        journal.append_event(
            draft(
                f"e{number}",
                timestamp=moment,
                event_type="custom",
                payload={"user": user},
            )
        )
    records = records_of(journal)
    assert [r["principal"]["principal_id"] for r in records] == [
        "urn:user:ann",
        "urn:user:ann",
        "urn:user:bob",
    ]
    assert records[2]["timestamp"] == records[1]["timestamp"]
    assert "event_timestamp" in records[2]["action_detail"]
    assert verify_aat(records).intact


def test_free_text_and_unlinked_results_are_not_passed_off(tmp_path):
    journal = SQLiteEventJournal(
        tmp_path / "j", tenant_id="t", agent_id="a", aat=PROFILE
    )
    for number, (kind, payload) in enumerate(
        [
            ("error", {"error": SECRET, "message": SECRET}),
            ("feedback", {"decision": SECRET, "reviewer": "Dana"}),
            ("tool_result", {"tool": "lookup", "output": SECRET}),
            ("custom", {"big": 2**60}),
            ("custom", {"big": 2**60 + 1}),
        ]
    ):
        journal.append_event(draft(f"e{number}", event_type=kind, payload=payload))
    records = records_of(journal)
    assert "Dana" not in json.dumps(records)
    assert records[3]["action_detail"]["error_code"] == "UNLINKED_TOOL_RESPONSE"
    hashes_seen = [r["action_detail"]["content_hash"] for r in records[4:]]
    assert hashes_seen[0] != hashes_seen[1]
    assert verify_aat(records).intact


def test_a_profile_is_checked():
    who = Principal("service", "urn:service:cron")
    for arguments in (
        ("support", "1.0.0", who),
        ("urn:agent:a", "one", who),
        ("urn:agent:a", "1.0.0", who, "L2"),
        ("urn:agent:a", "1.0.0", who, None, "lookup"),
    ):
        with pytest.raises(ValueError):
            AATProfile(*arguments)
    for arguments in (("robot", "urn:x:y"), ("human", "Dana Smith")):
        with pytest.raises(ValueError):
            Principal(*arguments)


def test_signing_level_needs_a_key(tmp_path):
    with pytest.raises(ValueError, match="signer"):
        SQLiteEventJournal(
            tmp_path / "j",
            tenant_id="t",
            agent_id="a",
            aat=AATProfile(
                "urn:agent:a", "1.0.0", Principal("agent", "urn:agent:b"), "L1"
            ),
        )


def test_es256_records_from_other_software(tmp_path):
    private = ec.generate_private_key(ec.SECP256R1())
    key = ES256Key(private.public_key())
    journal = SQLiteEventJournal(
        tmp_path / "j", tenant_id="t", agent_id="a", aat=PROFILE
    )
    session(journal)
    records = records_of(journal)
    before = None
    for record in records:
        if before:
            record["prev_hash"] = record_hash(before)
        if record is records[-1]:
            rechain(records, len(records) - 1)
        record["signer_kid"] = key.thumbprint  # ES256 is assumed
        der = private.sign(
            signed_digest(record), ec.ECDSA(utils.Prehashed(hashes.SHA256()))
        )
        raw = b"".join(n.to_bytes(32, "big") for n in utils.decode_dss_signature(der))
        record["signature"] = base64.urlsafe_b64encode(raw).decode().rstrip("=")
        # Attached afterwards, and never part of the chain.
        record["batch"] = {"epoch_id": "x"}
        before = record
    path = tmp_path / "s.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in records))
    public = tmp_path / "es256.pub"
    public.write_bytes(
        private.public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
        )
    )
    assert main(["aat-verify", str(path), "--trusted-key", str(public)]) == 0
    records[2]["signature"] = records[3]["signature"]
    assert "does not match" in messages(verify_aat(records, trusted_keys=[key]))


def test_command_line(tmp_path, capsys):
    key = SigningKey.generate()
    key.verify_key.save(tmp_path / "k.pub")
    path = tmp_path / "j"
    journal = SQLiteEventJournal(
        path, tenant_id="t", agent_id="a", aat=PROFILE, signer=key
    )
    session(journal)
    AuditTrail(journal, session_id="open").record(input=1, output=2, model="m")
    out = tmp_path / "aat"
    scope = ["--journal", str(path), "--tenant", "t", "--agent", "a"]
    assert main(["aat-export", *scope, "-o", str(out)]) == 0
    files = sorted(map(str, out.iterdir()))
    assert len(files) == 2
    result = tmp_path / "r.json"
    keys = ["--trusted-key", str(tmp_path / "k.pub")]
    assert main(["aat-verify", *files, *keys, "--json", str(result)]) == 0
    assert "was not closed" in capsys.readouterr().out
    assert {r["complete"] for r in json.loads(result.read_text()).values()} == {
        True,
        False,
    }
    text = open(files[0]).read()
    open(files[0], "w").write(
        text.replace("my-model", "ur-model").replace('"m"', '"n"')
    )
    assert main(["aat-verify", files[0]]) == 1
    open(files[0], "w").write('{"a":1,"a":2}\n')
    assert main(["aat-verify", files[0]]) == 2
    assert main(["aat-verify", *files, "--checkpoint", "1:" + "0" * 64]) == 2
    assert [read_aat(p) for p in export_aat(journal, out, session_id="chat-1")] == [
        records_of(journal, 0)
    ]


def test_junk_never_crashes_the_check():
    for junk in ([None], [{}], [[]], [{"action_detail": []}], [{"principal": 1}, {}]):
        assert verify_aat(junk).verdict == "broken"
    assert verify_aat([]).verdict == "empty"
    assert verify_aat([{"signature": 5, "signer_kid": [], "x": 10**400}]).problems


def test_an_existing_journal_can_start_keeping_records(open_journal):  # noqa: F811
    plain = open_journal()
    plain.append_event(draft("old"))
    assert plain.aat_sessions() == [] and plain.close_aat_session("s") is False
    journal = open_journal(aat=PROFILE)
    session(journal)
    assert verify_aat(records_of(journal)).complete
    assert journal.verify_chain().intact and journal.get_event("old") is not None
