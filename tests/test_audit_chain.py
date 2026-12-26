"""The hash chain, its signatures, exports, reports and the command line."""

from concurrent.futures import ThreadPoolExecutor
import json
import os
import sqlite3
import stat
from uuid import uuid4

import pytest

from agent_memory_sdk.events import (
    AuditTrail,
    Checkpoint,
    SQLiteEventJournal,
    export_journal,
    verify_export,
)
from agent_memory_sdk.events import migrations
from agent_memory_sdk.events.chain import ChainRecord, entry_hash, verify_records
from agent_memory_sdk.events.cli import main
from agent_memory_sdk.events.export import read_export
from agent_memory_sdk.events.models import json_bytes
from agent_memory_sdk.events.report import render_report
from tests.test_events import draft

pytest.importorskip("cryptography")
from agent_memory_sdk.events import SigningKey  # noqa: E402

TRIGGERS = "SELECT name FROM sqlite_master WHERE type = 'trigger'"


@pytest.fixture(params=["sqlite", "postgresql"])
def open_journal(request, tmp_path):
    """Open handles on one journal, on each database."""
    scope = {"tenant_id": str(uuid4()), "agent_id": "agent"}
    if request.param == "sqlite":
        path = tmp_path / "events.sqlite"
        return lambda **options: SQLiteEventJournal(path, **{**scope, **options})
    dsn = os.getenv("TEST_EVENT_JOURNAL_POSTGRES_DSN")
    if not dsn:
        pytest.skip("configure TEST_EVENT_JOURNAL_POSTGRES_DSN")
    from agent_memory_sdk.events.postgresql import PostgreSQLEventJournal

    return lambda **options: PostgreSQLEventJournal(dsn, **{**scope, **options})


def tamper(path, *statements):
    """Edit a journal the way someone with the file could: without its triggers."""
    with sqlite3.connect(path) as connection:
        for (name,) in connection.execute(TRIGGERS).fetchall():
            connection.execute(f'DROP TRIGGER "{name}"')
        for statement in statements:
            assert connection.execute(statement).rowcount > 0
    connection.close()


def messages(report):
    return " ".join(problem.message for problem in report.problems)


def test_chain_covers_events_replays_and_scopes(open_journal):
    store = open_journal()
    assert store.verify_chain().verdict == "empty"
    assert store.checkpoint() is None
    store.append_events([draft("one"), draft("two")])
    store.append_event(draft("one"))
    open_journal(agent_id="other").append_event(draft("one"))

    report = store.verify_chain()
    assert (report.verdict, report.entries, report.events) == ("intact", 2, 2)
    assert report.head == store.checkpoint()
    assert open_journal(agent_id="other").verify_chain().entries == 1


def test_concurrent_writers_build_one_chain(open_journal):
    store = open_journal()
    with ThreadPoolExecutor(max_workers=6) as executor:
        list(executor.map(lambda n: store.append_event(draft(str(n))), range(30)))
    report = store.verify_chain()
    assert report.intact and report.entries == 30


def test_long_chains_are_read_in_pages(open_journal, monkeypatch):
    monkeypatch.setattr("agent_memory_sdk.events.journal.CHAIN_PAGE_SIZE", 3)
    store = open_journal()
    store.append_events([draft(str(number)) for number in range(9)])
    assert store.verify_chain().entries == 9


def test_removing_content_keeps_the_chain_whole(open_journal, tmp_path):
    key = SigningKey.generate()
    store = open_journal(may_redact=True, signer=key)
    store.append_events([draft("keep"), draft("drop", payload={"text": "secret"})])
    assert store.redact_event("drop", actor="dana", reason="request-7")

    report = store.verify_chain(trusted_keys=[key.verify_key])
    assert (report.verdict, report.events, report.removed) == ("signed", 2, 1)
    path = tmp_path / "audit.jsonl"
    export_journal(store, path)
    assert "secret" not in path.read_text() and "request-7" in path.read_text()
    assert verify_export(path, trusted_keys=[key.verify_key]).verdict == "signed"
    # Without the salt, guessing the content does not reveal a match.
    dropped = store.chain_records()[1]
    assert dropped.salt is None and dropped.body is None


def test_signatures_need_a_trusted_key_and_can_rotate(open_journal):
    old, new, other = (SigningKey.generate() for _ in range(3))
    open_journal(signer=old).append_event(draft("one"))
    store = open_journal(signer=new)
    store.append_event(draft("two"))

    both = [old.verify_key, new.verify_key]
    assert store.verify_chain(trusted_keys=both).verdict == "signed"
    assert store.verify_chain().verdict == "intact"
    assert "did not list" in messages(store.verify_chain(trusted_keys=both[1:]))
    assert not store.verify_chain(trusted_keys=[other.verify_key]).intact
    open_journal().append_event(draft("three"))
    assert "not signed" in messages(store.verify_chain(trusted_keys=both))


@pytest.mark.parametrize(
    "statement, expected",
    [
        (
            "UPDATE journal_content SET body = replace(body, 'Coffee', 'Tea') "
            "WHERE row_id = 2",
            "changed after",
        ),
        ("DELETE FROM journal_content WHERE row_id = 2", "missing"),
        ("DELETE FROM journal_chain WHERE number = 2", "Expected entry 2"),
        ("DELETE FROM journal_chain WHERE number = 1", "Expected entry 1"),
        (
            "UPDATE journal_chain SET entry = replace(entry, 'project', 'other') "
            "WHERE number = 2",
            "entry was changed",
        ),
        ("UPDATE journal_content SET timestamp = '2020' WHERE row_id = 2", "columns"),
        ("UPDATE journal_events SET event_id = 'x' WHERE row_id = 2", "columns"),
    ],
)
def test_tampering_with_the_file_is_found(tmp_path, statement, expected):
    path = tmp_path / "events.sqlite"
    store = SQLiteEventJournal(path, tenant_id="t", agent_id="a")
    store.append_events([draft(name) for name in ("one", "two", "three")])
    tamper(path, statement)
    report = store.verify_chain()
    assert report.verdict == "broken"
    assert expected in messages(report)


def test_an_event_slipped_past_the_chain_is_found(tmp_path):
    path = tmp_path / "events.sqlite"
    store = SQLiteEventJournal(path, tenant_id="t", agent_id="a")
    store.append_event(draft("one"))
    with sqlite3.connect(path) as connection:
        connection.execute(
            "INSERT INTO journal_events VALUES (9, 2, 't', 'a', 'extra', 's', 1)"
        )
    connection.close()
    assert "outside the chain" in messages(store.verify_chain())


def test_a_rebuilt_chain_passes_only_without_a_key(tmp_path):
    real, forged = tmp_path / "real.sqlite", tmp_path / "forged.sqlite"
    key = SigningKey.generate()
    scope = {"tenant_id": "t", "agent_id": "a"}
    SQLiteEventJournal(real, signer=key, **scope).append_event(draft("one"))
    fake = SQLiteEventJournal(forged, signer=SigningKey.generate(), **scope)
    fake.append_event(draft("one", payload={"text": "forged"}))
    assert fake.verify_chain().verdict == "intact"
    assert fake.verify_chain(trusted_keys=[key.verify_key]).verdict == "broken"


def test_an_edited_entry_with_a_new_hash_is_still_found(tmp_path):
    key = SigningKey.generate()
    scope = {"tenant_id": "t", "agent_id": "a"}
    store = SQLiteEventJournal(tmp_path / "e.sqlite", signer=key, **scope)
    store.append_events([draft("one"), draft("two")])

    def edit(index):
        records = store.chain_records()
        entry = json.loads(records[index].entry)
        entry["recorded_at"] = "2020-01-01T00:00:00.000000+00:00"
        text = json_bytes(entry).decode()
        old = records[index]
        records[index] = ChainRecord(
            text, entry_hash(text), old.signature, old.salt, old.body
        )
        return records

    # The next entry holds the old hash.
    assert "does not follow" in messages(verify_records(edit(0)))
    # Nothing follows the last entry, so only its signature gives it away.
    last = verify_records(edit(1))
    assert last.intact and "clock went back" in last.warnings[0].message
    checked = verify_records(edit(1), trusted_keys=[key.verify_key])
    assert "signature does not match" in messages(checked)


def test_checkpoint_shows_records_cut_from_the_end(tmp_path):
    path = tmp_path / "events.sqlite"
    store = SQLiteEventJournal(path, tenant_id="t", agent_id="a")
    store.append_events([draft("one"), draft("two")])
    kept = Checkpoint.parse(str(store.checkpoint()))
    assert store.verify_chain(checkpoint=kept).intact
    export = tmp_path / "audit.jsonl"
    export_journal(store, export)
    export.write_text("".join(export.read_text().splitlines(True)[:-1]))
    assert verify_export(export).intact
    assert "stop at entry 1" in messages(verify_export(export, checkpoint=kept))
    with pytest.raises(ValueError, match="looks like"):
        Checkpoint.parse("2")


def test_older_journals_upgrade_and_report_what_is_not_covered(tmp_path):
    path = tmp_path / "events.sqlite"
    scope = {"tenant_id": "t", "agent_id": "a"}
    SQLiteEventJournal(path, **scope).append_events([draft("old"), draft("older")])
    # Turn the file back into the layout that 2.1.0 wrote.
    with sqlite3.connect(path) as connection:
        for name in ("journal_salts", "journal_chain"):
            connection.execute(f"DROP TABLE {name}")
        connection.execute("PRAGMA user_version = 2")
    connection.close()

    store = SQLiteEventJournal(path, may_redact=True, **scope)
    assert store.verify_chain().verdict == "empty"
    store.append_event(draft("new"))
    store.redact_event("old", actor="dana", reason="request")
    report = store.verify_chain()
    assert (report.verdict, report.entries, report.unchained) == ("intact", 2, 2)
    assert migrations.SCHEMA_VERSION == 3


def test_command_line_makes_keys_exports_and_checks(tmp_path, capsys):
    path, key_path = tmp_path / "events.sqlite", tmp_path / "signing.pem"
    assert main(["keygen", str(key_path)]) == 0
    assert stat.S_IMODE(key_path.stat().st_mode) == 0o600
    assert main(["keygen", str(key_path)]) == 2
    key = SigningKey.load(key_path)
    store = SQLiteEventJournal(path, tenant_id="t", agent_id="a", signer=key)
    AuditTrail(store).record(
        input="<script>alert(1)</script>", output="Refused", model="m", reviewer="Dana"
    )
    export, page, data = (str(tmp_path / name) for name in ("a.jsonl", "a.html", "j"))
    source = ["--journal", str(path), "--tenant", "t", "--agent", "a"]
    assert main(["export", *source, "-o", export]) == 0
    check = ["verify", export, "--trusted-key", f"{key_path}.pub"]
    assert main([*check, "--html", page, "--json", data]) == 0
    assert "SIGNED: 3 entries" in capsys.readouterr().out
    html = open(page).read()
    assert "&lt;script&gt;" in html and "<script" not in html and "Dana" in html
    assert json.load(open(data))["verdict"] == "signed"

    changed = open(export).read().replace("Refused", "Approved")
    open(export, "w").write(changed)
    assert main([*check, "--html", page]) == 1
    assert "BROKEN" in capsys.readouterr().out and "Problem" in open(page).read()
    open(export, "a").write("not json\n")
    assert main(check) == 2
    missing = ["--journal", str(tmp_path / "no"), "--tenant", "t", "--agent", "a"]
    assert main(["export", *missing, "-o", export]) == 2
    assert not (tmp_path / "no").exists()


def test_checking_survives_nonsense(tmp_path):
    store = SQLiteEventJournal(tmp_path / "e.sqlite", tenant_id="t", agent_id="a")
    store.append_event(draft("one"))
    export = tmp_path / "audit.jsonl"
    export_journal(store, export)
    header, line = export.read_text().splitlines()
    for entry in ("[]", "nope", '{"kind": "event"}', '{"position": [1]}'):
        record = {**json.loads(line), "entry": entry}
        export.write_text(header + "\n" + json.dumps(record) + "\n")
        scope, _, records = read_export(export)
        report = verify_export(export)
        assert report.verdict == "broken"
        assert "Broken" in render_report(records, report, scope)
