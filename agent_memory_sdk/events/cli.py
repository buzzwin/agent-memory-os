"""agent-memory-audit: make keys, export a journal and check an export."""

import argparse
import json
import os
import sys
from pathlib import Path

from .aat import export_aat, read_aat, verify_aat
from .chain import Checkpoint, verify_records
from .export import export_journal, read_export, write_private
from .report import render_report

DSN_VARIABLE = "AGENT_MEMORY_JOURNAL_DSN"


def _keygen(args):
    from .signing import SigningKey

    key = SigningKey.generate()
    public = f"{args.path}.pub"
    if os.path.exists(public):
        raise FileExistsError(f"{public} already exists")
    key.save(args.path)
    key.verify_key.save(public)
    print(f"Signing key: {args.path} (keep this secret)")
    print(f"Public key:  {public} (give this to whoever checks the records)")
    print(f"Key ID:      {key.key_id}")
    return 0


def _open(args):
    scope = {"tenant_id": args.tenant, "agent_id": args.agent}
    if args.journal:
        from .journal import SQLiteEventJournal

        if not Path(args.journal).is_file():
            raise FileNotFoundError(f"there is no journal at {args.journal}")
        return SQLiteEventJournal(args.journal, **scope)
    else:
        dsn = os.environ.get(DSN_VARIABLE)
        if not dsn:
            raise ValueError(f"pass --journal, or set {DSN_VARIABLE} for PostgreSQL")
        from .postgresql import PostgreSQLEventJournal

        return PostgreSQLEventJournal(dsn, **scope)


def _export(args):
    count = export_journal(_open(args), args.output)
    print(f"Wrote {count} entries to {args.output}")
    if not count:
        print("Check --tenant and --agent if you expected some.")
    return 0


def _verify(args):
    keys = None
    if args.trusted_key:
        from .signing import VerifyKey

        keys = [VerifyKey.load(path) for path in args.trusted_key]
    checkpoint = Checkpoint.parse(args.checkpoint) if args.checkpoint else None
    scope, unchained, records = read_export(args.file)
    report = verify_records(
        records,
        scope=scope,
        trusted_keys=keys,
        checkpoint=checkpoint,
        unchained=unchained,
    )
    if args.html:
        write_private(args.html, render_report(records, report, scope))
    if args.json:
        write_private(args.json, json.dumps(report.as_dict(), indent=2) + "\n")

    print(f"{report.verdict.upper()}: {report.entries} entries")
    for item in report.problems[:20]:
        print(f"  Entry {item.number}: {item.message}")
    if len(report.problems) > 20:
        print(f"  and {len(report.problems) - 20} more")
    if report.unchained:
        print(f"{report.unchained} events are older than the chain and not covered.")
    if report.verdict == "intact":
        print("Signatures were not checked. Pass --trusted-key to check them.")
    if report.head and not report.problems:
        print(f"Checkpoint: {report.head}")
    return 0 if report.intact else 1


def _aat_export(args):
    paths = export_aat(_open(args), args.output, session_id=args.session)
    for path in paths:
        print(path)
    print(f"Wrote {len(paths)} sessions to {args.output}")
    if not paths:
        print("Check the scope, and that the journal was opened with aat=.")
    return 0


def _aat_verify(args):
    keys = None
    if args.trusted_key:
        from .signing import load_verify_key

        keys = [load_verify_key(path) for path in args.trusted_key]
    checkpoint = Checkpoint.parse(args.checkpoint) if args.checkpoint else None
    if checkpoint and len(args.files) > 1:
        raise ValueError("a checkpoint belongs to one session, so pass one file")
    results = {}
    for path in args.files:
        report = verify_aat(read_aat(path), trusted_keys=keys, checkpoint=checkpoint)
        results[path] = report
        print(f"{report.verdict.upper()}: {report.records} records in {path}")
        for label, items in (("", report.problems), ("Note: ", report.warnings)):
            for item in items[:20]:
                print(f"  {label}Record {item.number}: {item.message}")
            if len(items) > 20:
                print(f"  and {len(items) - 20} more")
        if report.intact:
            if not report.complete:
                print("  The session was not closed, so newer records may be missing.")
            if not report.signatures_checked:
                print("  Signatures were not checked. Pass --trusted-key to do so.")
            print(f"  Checkpoint: {report.head}")
    if args.json:
        found = {path: report.as_dict() for path, report in results.items()}
        write_private(args.json, json.dumps(found, indent=2) + "\n")
    return 0 if all(report.intact for report in results.values()) else 1


def main(argv=None):
    parser = argparse.ArgumentParser(prog="agent-memory-audit", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    keygen = commands.add_parser("keygen", help="make a signing key")
    keygen.add_argument("path")
    keygen.set_defaults(run=_keygen)

    export = commands.add_parser("export", help="save a journal to a file")
    export.add_argument("--journal", help="path of a SQLite journal")
    export.add_argument("--tenant", required=True)
    export.add_argument("--agent", required=True)
    export.add_argument("-o", "--output", required=True)
    export.set_defaults(run=_export)

    verify = commands.add_parser("verify", help="check an exported file")
    verify.add_argument("file")
    verify.add_argument(
        "--trusted-key", action="append", help="a public key file; repeat if rotated"
    )
    verify.add_argument("--checkpoint", help="an earlier checkpoint you kept")
    verify.add_argument("--html", help="write a readable report")
    verify.add_argument("--json", help="write a machine-readable report")
    verify.set_defaults(run=_verify)

    aat_export = commands.add_parser(
        "aat-export", help="save Agent Audit Trail records, one file per session"
    )
    aat_export.add_argument("--journal", help="path of a SQLite journal")
    aat_export.add_argument("--tenant", required=True)
    aat_export.add_argument("--agent", required=True)
    aat_export.add_argument("--session", help="only this session")
    aat_export.add_argument("-o", "--output", required=True, help="a folder")
    aat_export.set_defaults(run=_aat_export)

    aat_verify = commands.add_parser(
        "aat-verify", help="check Agent Audit Trail files from any software"
    )
    aat_verify.add_argument("files", nargs="+")
    aat_verify.add_argument(
        "--trusted-key", action="append", help="a public key file; repeat if several"
    )
    aat_verify.add_argument("--checkpoint", help="an earlier checkpoint you kept")
    aat_verify.add_argument("--json", help="write a machine-readable report")
    aat_verify.set_defaults(run=_aat_verify)

    args = parser.parse_args(argv)
    try:
        return args.run(args)
    except (OSError, ValueError, ImportError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
