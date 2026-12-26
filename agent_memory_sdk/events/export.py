"""Write a journal's chain to a file that can be checked without the journal."""

import json
import os
from typing import List, Tuple

from .chain import ChainRecord, ChainReport, verify_records
from .journal import SQLJournal

FORMAT = "agent-memory-audit"
FORMAT_VERSION = 1


def write_private(path, text: str) -> None:
    """Replace a file with content that only its owner can read."""
    temporary = f"{path}.{os.getpid()}.tmp"
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as file:
            file.write(text)
        os.replace(temporary, path)
    except BaseException:
        os.unlink(temporary)
        raise


def export_journal(journal: SQLJournal, path) -> int:
    """Save the chain and its events as JSON lines. Return the number of entries."""
    records, unchained, problems = journal._read_chain()
    if problems:
        raise ValueError(
            "the journal does not match its chain, so it was not exported: "
            + problems[0].message
        )
    tenant_id, agent_id = journal.scope
    lines = [
        {
            "format": FORMAT,
            "version": FORMAT_VERSION,
            "tenant_id": tenant_id,
            "agent_id": agent_id,
            "unchained": unchained,
        }
    ]
    lines.extend(vars(record) for record in records)
    write_private(
        path, "".join(json.dumps(line, ensure_ascii=False) + "\n" for line in lines)
    )
    return len(records)


def read_export(path) -> Tuple[Tuple[str, str], int, List[ChainRecord]]:
    """Return the scope, the number of unchained events and the records."""
    records: List[ChainRecord] = []
    with open(path, encoding="utf-8", newline="\n") as file:
        try:
            header = json.loads(file.readline())
            if header["format"] != FORMAT or header["version"] != FORMAT_VERSION:
                raise ValueError
            scope = (str(header["tenant_id"]), str(header["agent_id"]))
            unchained = int(header["unchained"])
        except (ValueError, KeyError, TypeError) as error:
            raise ValueError(f"{path} is not an audit export") from error
        for number, line in enumerate(file, 2):
            try:
                record = ChainRecord(**json.loads(line))
            except (ValueError, TypeError) as error:
                raise ValueError(f"line {number} of {path} cannot be read") from error
            required = (record.entry, record.hash)
            optional = (record.signature, record.salt, record.body)
            if not all(isinstance(item, str) for item in required) or not all(
                item is None or isinstance(item, str) for item in optional
            ):
                raise ValueError(f"line {number} of {path} cannot be read")
            records.append(record)
    return scope, unchained, records


def verify_export(path, *, trusted_keys=None, checkpoint=None) -> ChainReport:
    scope, unchained, records = read_export(path)
    return verify_records(
        records,
        scope=scope,
        trusted_keys=trusted_keys,
        checkpoint=checkpoint,
        unchained=unchained,
    )


__all__ = [
    "export_journal",
    "read_export",
    "verify_export",
    "write_private",
]
