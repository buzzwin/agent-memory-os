# Event journal security

The Python journal runs inside a trusted application process. Bind tenant and
agent IDs from authenticated application context. Grant a redaction-capable
handle only to an authorized operator and supply their authenticated identity as
the audit actor. Filesystem access bypasses SDK authorization. Restrict access
to the database, its temporary files, and its backups. Use an encrypted volume
when at-rest encryption is required.

Ingest only externally observable data. Filter credentials, private reasoning,
and sensitive personal information in the calling application before building
an event. Classification and retention labels are recorded for policy
evaluation. Automated expiry and configurable filters remain on the roadmap.

Results are untrusted structured data. Keep them outside system and developer
instructions and run any proposed tool action through application policy. The
SDK returns records and performs no agent actions. Queries bind parameters and
enforce limits on result count, full-text terms, SQLite execution time, event
size, and reconstructed context size. Full-text queries search the JSON payload.
The shared index can exhibit timing and resource contention across scopes.

Redaction atomically deletes content from live history and full-text results.
Event ID, scope, stream, sequence and a minimal operator audit entry remain.
Keep actor and reason identifiers free of sensitive content. File backups,
copies, SQLite index pages and previously returned records are subject to
deployment-specific sanitization and expiry. Live removal does not guarantee
forensic erasure. SQL projection documents are removed in the same transaction as their source.
Legacy semantic stores are independently managed. If an adapter supplies
source IDs, hybrid retrieval suppresses memories with missing sources, but
deleting a separate legacy copy requires its own governance workflow.

The hash chain shows later edits, but only to a reader who checks it. Sign it,
keep the signing key away from database administrators, and store checkpoints
elsewhere. The [audit trail guide](../audit-trail.md) lists what a check cannot
show. Exports hold the same content as the journal and need the same protection.
