"""PostgreSQL journal with a dedicated schema and native text search."""

from contextlib import closing, contextmanager
import json

from .aat import AAT_SCHEMA, AATWriter
from .chain import CHAIN_SCHEMA
from .journal import QueryBudgetExceeded, SQLJournal, _identifier
from .migrations import INITIAL_SCHEMA, PROJECTION_SCHEMA


def _schema_sql():
    # The relational envelope, index, and projection layouts match SQLite.
    tables = (*INITIAL_SCHEMA[:5], INITIAL_SCHEMA[6], *PROJECTION_SCHEMA)
    for statement in tables:
        statement = statement.replace("INTEGER", "BIGINT")
        if statement.startswith("CREATE TABLE journal_events"):
            statement = statement.replace(
                "row_id BIGINT PRIMARY KEY",
                "row_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY",
            )
        yield statement
    yield """CREATE TABLE journal_search (
        rowid BIGINT PRIMARY KEY REFERENCES journal_content(row_id) ON DELETE CASCADE,
        body TEXT NOT NULL,
        terms tsvector GENERATED ALWAYS AS (to_tsvector('pg_catalog.simple', body)) STORED
    )"""
    yield "CREATE INDEX journal_search_terms ON journal_search USING gin (terms)"
    yield """CREATE FUNCTION journal_immutable() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN RAISE EXCEPTION 'journal records are immutable'; END
    $$"""
    yield """CREATE FUNCTION journal_check_redaction() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM journal_redactions WHERE row_id = OLD.row_id) THEN
                RAISE EXCEPTION 'journal deletion requires an audit record';
            END IF;
            RETURN OLD;
        END
    $$"""
    for table in ("journal_events", "journal_redactions", "journal_content"):
        operations = "UPDATE" if table == "journal_content" else "UPDATE OR DELETE"
        yield f"""CREATE TRIGGER immutable BEFORE {operations} ON {table}
                  FOR EACH ROW EXECUTE FUNCTION journal_immutable()"""
    yield """CREATE TRIGGER governed_delete BEFORE DELETE ON journal_content
             FOR EACH ROW EXECUTE FUNCTION journal_check_redaction()"""


def _chain_sql():
    for statement in CHAIN_SCHEMA:
        yield statement.replace("INTEGER", "BIGINT")
    for table, operations in (
        ("journal_chain", "UPDATE OR DELETE"),
        ("journal_salts", "UPDATE"),
    ):
        yield f"""CREATE TRIGGER immutable BEFORE {operations} ON {table}
                  FOR EACH ROW EXECUTE FUNCTION journal_immutable()"""
    yield """CREATE TRIGGER governed_delete BEFORE DELETE ON journal_salts
             FOR EACH ROW EXECUTE FUNCTION journal_check_redaction()"""


def _aat_sql():
    for statement in AAT_SCHEMA:
        yield statement.replace("INTEGER", "BIGINT")
    yield """CREATE FUNCTION journal_check_tombstone() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM journal_redactions WHERE row_id = OLD.row_id) THEN
                RAISE EXCEPTION 'audit records are immutable';
            END IF;
            RETURN NEW;
        END
    $$"""
    yield """CREATE TRIGGER governed_update BEFORE UPDATE ON journal_aat
             FOR EACH ROW EXECUTE FUNCTION journal_check_tombstone()"""
    yield """CREATE TRIGGER immutable BEFORE DELETE ON journal_aat
             FOR EACH ROW EXECUTE FUNCTION journal_immutable()"""


class _Connection:
    def __init__(self, cursor):
        self.cursor = cursor

    def execute(self, sql, parameters=()):
        self.cursor.execute(sql.replace("?", "%s"), parameters)
        return self.cursor


class PostgreSQLEventJournal(SQLJournal):
    """PostgreSQL 12+ journal. Supply a DSN for a trusted application role."""

    _text_match = "journal_search.terms @@ plainto_tsquery('pg_catalog.simple', ?)"

    def __init__(
        self,
        dsn: str,
        *,
        tenant_id: str,
        agent_id: str,
        may_redact: bool = False,
        signer=None,
        aat=None,
    ):
        import psycopg2

        self._driver = psycopg2
        self._dsn = dsn
        self._scope = (_identifier(tenant_id), _identifier(agent_id))
        self._may_redact = may_redact
        self._signer = signer
        writer = AATWriter(self._scope, aat, signer)
        with self._transaction(write=True, migrate=True) as connection:
            connection.execute("SELECT pg_advisory_xact_lock(1095585619)")
            connection.execute("CREATE SCHEMA IF NOT EXISTS agent_memory_journal")
            connection.execute("""CREATE TABLE IF NOT EXISTS journal_migration (
                       singleton BOOLEAN PRIMARY KEY CHECK (singleton),
                       version INTEGER NOT NULL
                   )""")
            row = connection.execute("SELECT version FROM journal_migration").fetchone()
            if row is None:
                for statement in _schema_sql():
                    connection.execute(statement)
                connection.execute("INSERT INTO journal_migration VALUES (TRUE, 1)")
                row = {"version": 1}
            if row["version"] == 1:
                for statement in _chain_sql():
                    connection.execute(statement)
                connection.execute("UPDATE journal_migration SET version = 2")
                row = {"version": 2}
            if row["version"] == 2 and aat is not None:
                for statement in _aat_sql():
                    connection.execute(statement)
                connection.execute("UPDATE journal_migration SET version = 3")
                row = {"version": 3}
            if row["version"] not in (2, 3):
                raise ValueError("unsupported PostgreSQL journal schema")
            if row["version"] == 3:
                self._aat = writer

    @contextmanager
    def _transaction(self, *, write=False, migrate=False):
        from psycopg2.extras import RealDictCursor

        with closing(self._driver.connect(self._dsn, connect_timeout=5)) as raw:
            if not write:
                raw.set_session(isolation_level="REPEATABLE READ", readonly=True)
            with raw, raw.cursor(cursor_factory=RealDictCursor) as cursor:
                connection = _Connection(cursor)
                connection.execute(
                    "SET LOCAL search_path TO agent_memory_journal, pg_catalog"
                )
                connection.execute("SET LOCAL lock_timeout TO '5s'")
                if write and not migrate:
                    connection.execute(
                        "SELECT pg_advisory_xact_lock(hashtextextended(?, 0))",
                        (json.dumps(self._scope),),
                    )
                if not write:
                    connection.execute("SET LOCAL statement_timeout TO '1s'")
                try:
                    yield connection
                except self._driver.errors.QueryCanceled as error:
                    if not write:
                        raise QueryBudgetExceeded(
                            "history query exceeded its PostgreSQL time budget"
                        ) from error
                    raise

    def _insert_envelope(self, connection, parameters):
        return connection.execute(
            self._insert_envelope_sql + " RETURNING row_id",
            parameters,
        ).fetchone()["row_id"]

    def _search_terms(self, terms):
        return " ".join(terms)
