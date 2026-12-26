"""
SQLite storage backend for Agent Memory OS

Provides persistent storage using SQLite database.
"""

import sqlite3
import json
import sys
from datetime import datetime
from typing import List, Optional, Dict, Any
from pathlib import Path

from ..models import MemoryEntry, MemoryType
from .base_store import BaseStore
from .text_search import search_terms

# Full-text index over note content. Triggers maintain it, so it also stays
# correct when an older version of this package writes to the same file.
# memory_search_ids gives each note a stable integer key, because VACUUM may
# renumber the implicit rowids of the memories table.
_SEARCH_SCHEMA = (
    """CREATE TABLE memory_search_ids (
        search_id INTEGER PRIMARY KEY,
        memory_id TEXT NOT NULL UNIQUE
    )""",
    """CREATE VIRTUAL TABLE memory_search USING fts5(
        content, tokenize = 'porter unicode61 remove_diacritics 2'
    )""",
    # Notes are saved with INSERT OR REPLACE, which does not fire the delete
    # trigger, so the insert trigger clears any previous text itself.
    """CREATE TRIGGER memory_search_insert AFTER INSERT ON memories BEGIN
        INSERT INTO memory_search_ids (memory_id)
            SELECT NEW.id WHERE NOT EXISTS
                (SELECT 1 FROM memory_search_ids WHERE memory_id = NEW.id);
        DELETE FROM memory_search WHERE rowid =
            (SELECT search_id FROM memory_search_ids WHERE memory_id = NEW.id);
        INSERT INTO memory_search (rowid, content)
            SELECT search_id, NEW.content FROM memory_search_ids
            WHERE memory_id = NEW.id;
    END""",
    """CREATE TRIGGER memory_search_update AFTER UPDATE OF content ON memories BEGIN
        UPDATE memory_search SET content = NEW.content WHERE rowid =
            (SELECT search_id FROM memory_search_ids WHERE memory_id = NEW.id);
    END""",
    """CREATE TRIGGER memory_search_delete AFTER DELETE ON memories BEGIN
        DELETE FROM memory_search WHERE rowid =
            (SELECT search_id FROM memory_search_ids WHERE memory_id = OLD.id);
        DELETE FROM memory_search_ids WHERE memory_id = OLD.id;
    END""",
    "INSERT INTO memory_search_ids (memory_id) SELECT id FROM memories",
    """INSERT INTO memory_search (rowid, content)
        SELECT search_id, content FROM memory_search_ids
        JOIN memories ON memories.id = memory_id""",
)


class SQLiteStore(BaseStore):
    """SQLite-based storage backend for memory entries"""

    def __init__(self, db_path: str = "agent_memory.db"):
        """
        Initialize SQLite store

        Args:
            db_path: Path to SQLite database file
        """
        self.db_path = db_path
        self._init_database()

    def _init_database(self):
        """Initialize database tables"""
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS memories (
                    id TEXT PRIMARY KEY,
                    content TEXT NOT NULL,
                    memory_type TEXT NOT NULL,
                    agent_id TEXT,
                    session_id TEXT,
                    timestamp TEXT NOT NULL,
                    metadata TEXT,
                    embedding TEXT,
                    importance REAL DEFAULT 5.0,
                    tags TEXT,
                    last_accessed TEXT
                )
            """)

            # Create indexes for better query performance
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_memory_type ON memories(memory_type)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_agent_id ON memories(agent_id)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_session_id ON memories(session_id)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_timestamp ON memories(timestamp)"
            )

            # Add new columns if they don't exist (migration)
            self._migrate_database(conn)

        self._init_search_index()

    def _init_search_index(self):
        """Create the full-text index, filling it from any existing notes"""
        exists = "SELECT 1 FROM sqlite_master WHERE name = 'memory_search'"
        with sqlite3.connect(self.db_path) as conn:
            if conn.execute(exists).fetchone():
                return
            # Take the write lock before checking again, so that only one of
            # several processes opening the same file builds the index.
            conn.execute("BEGIN IMMEDIATE")
            if not conn.execute(exists).fetchone():
                for statement in _SEARCH_SCHEMA:
                    conn.execute(statement)

    def _migrate_database(self, conn):
        """Migrate database schema to add new columns"""
        try:
            # Check if importance column exists
            cursor = conn.execute("PRAGMA table_info(memories)")
            columns = [column[1] for column in cursor.fetchall()]

            if "importance" not in columns:
                conn.execute(
                    "ALTER TABLE memories ADD COLUMN importance REAL DEFAULT 5.0"
                )

            if "tags" not in columns:
                conn.execute("ALTER TABLE memories ADD COLUMN tags TEXT")

            if "last_accessed" not in columns:
                conn.execute("ALTER TABLE memories ADD COLUMN last_accessed TEXT")

        except Exception as e:
            print(f"Warning: Database migration failed: {e}", file=sys.stderr)

    def save_memory(self, memory: MemoryEntry) -> bool:
        """
        Save a memory entry to the database

        Args:
            memory: MemoryEntry to save

        Returns:
            True if successful, False otherwise
        """
        try:
            with sqlite3.connect(self.db_path) as conn:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO memories 
                    (id, content, memory_type, agent_id, session_id, timestamp, metadata, embedding, importance, tags, last_accessed)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                    (
                        memory.id,
                        memory.content,
                        memory.memory_type.value,
                        memory.agent_id,
                        memory.session_id,
                        memory.timestamp.isoformat(),
                        json.dumps(memory.metadata),
                        json.dumps(memory.embedding) if memory.embedding else None,
                        memory.importance,
                        json.dumps(memory.tags),
                        (
                            memory.last_accessed.isoformat()
                            if memory.last_accessed
                            else None
                        ),
                    ),
                )
                return True
        except Exception as e:
            print(f"Error saving memory: {e}", file=sys.stderr)
            return False

    def get_memory(self, memory_id: str) -> Optional[MemoryEntry]:
        """
        Retrieve a memory entry by ID

        Args:
            memory_id: ID of the memory to retrieve

        Returns:
            MemoryEntry if found, None otherwise
        """
        try:
            with sqlite3.connect(self.db_path) as conn:
                cursor = conn.execute(
                    """
                    SELECT id, content, memory_type, agent_id, session_id, 
                           timestamp, metadata, embedding, importance, tags, last_accessed
                    FROM memories WHERE id = ?
                """,
                    (memory_id,),
                )

                row = cursor.fetchone()
                if row:
                    return self._row_to_memory_entry(row)
                return None
        except Exception as e:
            print(f"Error retrieving memory: {e}", file=sys.stderr)
            return None

    def search_memories(
        self,
        query: Optional[str] = None,
        memory_type: Optional[MemoryType] = None,
        agent_id: Optional[str] = None,
        session_id: Optional[str] = None,
        limit: int = 50,
    ) -> List[MemoryEntry]:
        """
        Search for memories with various filters

        Args:
            query: Words to look for in content. Notes containing the whole
                query come first, then notes sharing any of its words, ranked
                by relevance, then notes where it is part of a word. Common
                words such as "the" are ignored.
            memory_type: Filter by memory type
            agent_id: Filter by agent ID
            session_id: Filter by session ID
            limit: Maximum number of results

        Returns:
            List of matching MemoryEntry objects
        """
        try:
            with sqlite3.connect(self.db_path) as conn:
                sql = "SELECT id, content, memory_type, agent_id, session_id, timestamp, metadata, embedding, importance, tags, last_accessed FROM memories"
                params: List[Any] = []
                order = "timestamp DESC"

                if query:
                    terms = search_terms(query)
                    phrase = "instr(lower(content), lower(?)) > 0"
                    if terms:
                        sql += """ LEFT JOIN (
                            SELECT memory_id, bm25(memory_search) AS score
                            FROM memory_search JOIN memory_search_ids
                                ON search_id = memory_search.rowid
                            WHERE memory_search MATCH ?
                        ) AS words ON words.memory_id = memories.id
                        WHERE (score IS NOT NULL OR """
                        params.append(" OR ".join(f'"{term}"' for term in terms))
                        sql += f"{phrase})"
                        # bm25 is negative, and lower is better.
                        order = f"score IS NULL, {phrase} DESC, score, {order}"
                    else:
                        sql += f" WHERE {phrase}"
                    params.append(query)
                else:
                    sql += " WHERE 1=1"

                if memory_type:
                    sql += " AND memory_type = ?"
                    params.append(memory_type.value)

                if agent_id:
                    sql += " AND agent_id = ?"
                    params.append(agent_id)

                if session_id:
                    sql += " AND session_id = ?"
                    params.append(session_id)

                sql += f" ORDER BY {order} LIMIT ?"
                if query and terms:
                    params.append(query)
                params.append(limit)

                cursor = conn.execute(sql, params)
                return [self._row_to_memory_entry(row) for row in cursor.fetchall()]
        except Exception as e:
            print(f"Error searching memories: {e}", file=sys.stderr)
            return []

    def get_timeline(
        self,
        agent_id: Optional[str] = None,
        start_time: Optional[datetime] = None,
        end_time: Optional[datetime] = None,
        limit: int = 100,
    ) -> List[MemoryEntry]:
        """
        Get chronological timeline of memories

        Args:
            agent_id: Filter by agent ID
            start_time: Start of time range
            end_time: End of time range
            limit: Maximum number of results

        Returns:
            List of MemoryEntry objects in chronological order
        """
        try:
            with sqlite3.connect(self.db_path) as conn:
                sql = "SELECT id, content, memory_type, agent_id, session_id, timestamp, metadata, embedding, importance, tags, last_accessed FROM memories WHERE 1=1"
                params: List[Any] = []

                if agent_id:
                    sql += " AND agent_id = ?"
                    params.append(agent_id)

                if start_time:
                    sql += " AND timestamp >= ?"
                    params.append(start_time.isoformat())

                if end_time:
                    sql += " AND timestamp <= ?"
                    params.append(end_time.isoformat())

                sql += " ORDER BY timestamp ASC LIMIT ?"
                params.append(limit)

                cursor = conn.execute(sql, params)
                return [self._row_to_memory_entry(row) for row in cursor.fetchall()]
        except Exception as e:
            print(f"Error getting timeline: {e}", file=sys.stderr)
            return []

    def _row_to_memory_entry(self, row) -> MemoryEntry:
        """Convert database row to MemoryEntry"""
        # Handle both old and new schema (backward compatibility)
        if len(row) >= 11:  # New schema with importance, tags, last_accessed
            return MemoryEntry(
                id=row[0],
                content=row[1],
                memory_type=MemoryType(row[2]),
                agent_id=row[3],
                session_id=row[4],
                timestamp=datetime.fromisoformat(row[5]),
                metadata=json.loads(row[6]) if row[6] else {},
                embedding=json.loads(row[7]) if row[7] else None,
                importance=row[8] if row[8] is not None else 5.0,
                tags=json.loads(row[9]) if row[9] else [],
                last_accessed=datetime.fromisoformat(row[10]) if row[10] else None,
            )
        else:  # Old schema
            return MemoryEntry(
                id=row[0],
                content=row[1],
                memory_type=MemoryType(row[2]),
                agent_id=row[3],
                session_id=row[4],
                timestamp=datetime.fromisoformat(row[5]),
                metadata=json.loads(row[6]) if row[6] else {},
                embedding=json.loads(row[7]) if row[7] else None,
            )

    def delete_memory(self, memory_id: str) -> bool:
        """
        Delete a memory by ID

        Args:
            memory_id: ID of the memory to delete

        Returns:
            True if successful, False otherwise
        """
        try:
            with sqlite3.connect(self.db_path) as conn:
                cursor = conn.execute("DELETE FROM memories WHERE id = ?", (memory_id,))
                return cursor.rowcount > 0
        except Exception as e:
            print(f"Error deleting memory: {e}", file=sys.stderr)
            return False

    def get_all_memories(self, limit: int = 10000) -> List[MemoryEntry]:
        """
        Get all memories in the system

        Args:
            limit: Maximum number of memories to retrieve

        Returns:
            List of all MemoryEntry objects
        """
        return self.search_memories(limit=limit)
