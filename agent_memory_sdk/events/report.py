"""Show a checked chain as one HTML page that needs no network or scripts."""

import json
from html import escape
from typing import Dict, List, Sequence, Tuple

from .chain import ChainRecord, ChainReport, parse_entry

MAX_SHOWN = 2000

_LABELS = {
    "observation": "Was given",
    "user_message": "User said",
    "agent_response": "Answered",
    "tool_invocation": "Used a tool",
    "tool_result": "Tool returned",
    "decision": "Decided",
    "action": "Did",
    "error": "Failed",
    "verification": "Checked a policy",
    "feedback": "Reviewed by a person",
}
_VERDICTS = {
    "signed": (
        "Signed and unbroken",
        "No entry was changed, dropped or reordered, and every entry was signed "
        "with a key you trust.",
    ),
    "intact": (
        "Unbroken, signatures not checked",
        "The entries follow each other. Someone able to rewrite all of them could "
        "still have rebuilt the chain. Check it with a trusted key to rule that out.",
    ),
    "broken": (
        "Broken",
        "These records do not match what was written. See the problems below.",
    ),
    "empty": ("Nothing to check", "There are no chained entries here."),
}
_STYLE = """
:root{color-scheme:light dark;--ink:light-dark(#17211d,#e8eeea);
--soft:light-dark(#5b6862,#9fada6);--line:light-dark(#d5ddd9,#34403a);
--page:light-dark(#fff,#121815);--ok:light-dark(#0b6b45,#5fd3a0);
--warn:light-dark(#865300,#f0b95a);--bad:light-dark(#b3231b,#ff8f86)}
*{box-sizing:border-box}
body{margin:0;background:var(--page);color:var(--ink);
font:16px/1.5 system-ui,sans-serif}
main{max-width:880px;margin:auto;padding:40px 20px 80px}
h1{font-size:32px;line-height:1.15;margin:4px 0 8px}
h2{font-size:21px;margin:44px 0 4px}
h3{font-size:16px;margin:28px 0 4px}
p{margin:0 0 8px;max-width:68ch;overflow-wrap:anywhere}
.soft{color:var(--soft)}
.signed{color:var(--ok)}.intact,.empty{color:var(--warn)}.broken{color:var(--bad)}
ol{list-style:none;margin:0;padding:0}
li{display:grid;grid-template-columns:190px minmax(0,1fr);gap:4px 20px;
padding:10px 0;border-top:1px solid var(--line)}
pre{margin:0;white-space:pre-wrap;overflow-wrap:anywhere;
font:14px/1.5 ui-monospace,Menlo,monospace}
.flag{color:var(--bad);font-weight:600}
@media(max-width:560px){li{grid-template-columns:1fr}}
@media print{main{padding:0;max-width:none}li{break-inside:avoid}}
"""


# The order a reader needs. Anything else follows.
_ORDER = ("tool", "policy", "status", "details", "input", "output", "tool_calls")


def _text(value) -> str:
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False, indent=2)


def _describe(body) -> str:
    payload = dict(body.get("payload") or {})
    if body.get("event_type") == "feedback" and "reviewer" in payload:
        said = f"{payload['reviewer']}: {payload.get('decision', '')}"
        return said + (f"\n{payload['note']}" if payload.get("note") else "")
    lines = []
    names = [name for name in _ORDER if name in payload]
    for name in names + [name for name in payload if name not in _ORDER]:
        value = payload[name]
        if value in (None, "", {}, []):
            continue
        if isinstance(value, dict) and name == "tokens":
            value = {key: item for key, item in value.items() if item is not None}
            if not value:
                continue
            value = ", ".join(f"{key} {item}" for key, item in value.items())
        lines.append(f"{name.replace('_', ' ')}: {_text(value)}")
    return "\n".join(lines)


def render_report(
    records: Sequence[ChainRecord], report: ChainReport, scope: Tuple[str, str]
) -> str:
    title, meaning = _VERDICTS[report.verdict]
    flagged = {problem.number for problem in report.problems}
    facts = [
        f"{report.entries} entries: {report.events} events and "
        f"{report.removed} {'removal' if report.removed == 1 else 'removals'}."
    ]
    if report.unchained:
        facts.append(
            f"{report.unchained} events are older than the chain and are not covered."
        )
    if report.head:
        facts.append(f"Last entry: {report.head}")
    if report.key_ids:
        facts.append("Signing keys: " + ", ".join(map(str, report.key_ids)))
    if not report.checkpoint_checked:
        facts.append(
            "No checkpoint was given, so this cannot show whether the newest "
            "entries were cut off."
        )

    parts = [
        f"<p class=soft>Audit trail for {escape(scope[1])}, {escape(scope[0])}</p>",
        f'<h1 class="{report.verdict}">{escape(title)}</h1>',
        f"<p>{escape(meaning)}</p>",
        *(f"<p class=soft>{escape(fact)}</p>" for fact in facts),
    ]
    for heading, found in (
        ("Problems", report.problems),
        ("Worth a look", report.warnings),
    ):
        if found:
            parts.append(f"<h2>{heading}</h2><ol>")
            parts.extend(
                f"<li><span>{f'Entry {item.number}' if item.number else 'Journal'}"
                f"</span><span>{escape(item.message)}</span></li>"
                for item in found[:MAX_SHOWN]
            )
            parts.append("</ol>")

    parts.append("<h2>What happened</h2>")
    if len(records) > MAX_SHOWN:
        parts.append(
            f"<p class=soft>The newest {MAX_SHOWN} of {len(records)} entries are "
            "shown. All of them were checked.</p>"
        )
    parts.extend(_activity(records, flagged))
    return (
        '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<meta http-equiv="Content-Security-Policy" '
        "content=\"default-src 'none'; style-src 'unsafe-inline'\">"
        f"<title>{escape(title)}: {escape(scope[1])}</title><style>{_STYLE}</style>"
        f"</head><body><main>{''.join(parts)}</main></body></html>"
    )


def _activity(records, flagged) -> List[str]:
    groups: Dict[str, List[str]] = {}
    traces: Dict[str, List[str]] = {}
    first = max(0, len(records) - MAX_SHOWN)
    for number, record in enumerate(records[first:], first + 1):
        try:
            entry = parse_entry(record)
            body = json.loads(record.body) if record.body is not None else {}
        except ValueError:
            entry, body = {}, {}
        if not isinstance(body, dict):
            body = {}
        if entry.get("kind") == "removal":
            group, label = "Removals", "Content removed"
            detail = (
                f"Event {entry.get('event_id')} by {entry.get('actor')}, "
                f"reason: {entry.get('reason')}"
            )
        elif record.body is None:
            group, label = "Removals", "Removed event"
            detail = f"{entry.get('event_id')}: the content is no longer stored"
        else:
            group = f"Run {body.get('correlation_id') or body.get('stream_id')}"
            label = _LABELS.get(
                str(body.get("event_type")), str(body.get("event_type"))
            )
            detail = _describe(body)
            trace = str((body.get("metadata") or {}).get("langsmith_trace_id") or "")
            if trace and trace not in traces.setdefault(group, []):
                traces[group].append(trace)
        when = str(body.get("timestamp") or entry.get("recorded_at") or "")
        mark = "<br><span class=flag>Problem</span>" if number in flagged else ""
        groups.setdefault(group, []).append(
            f"<li><span>{escape(label)}<br><small class=soft>"
            f"{number} · {escape(when[:19].replace('T', ' '))} UTC</small>{mark}</span>"
            f"<pre>{escape(detail)}</pre></li>"
        )
    removals = groups.pop("Removals", None)
    if removals:
        groups["Removals"] = removals
    return [
        f"<h3>{escape(name)}</h3>"
        + "".join(
            f"<p class=soft>LangSmith trace {escape(trace)}</p>"
            for trace in traces.get(name, ())
        )
        + f"<ol>{''.join(items)}</ol>"
        for name, items in groups.items()
    ]
