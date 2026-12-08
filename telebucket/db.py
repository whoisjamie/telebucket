# telebucket/db.py

import re # <-- NEW IMPORT for regular expressions
import logging
import aiosqlite
from pathlib import Path
from datetime import datetime
from typing import List, Optional, Union, Dict

logger = logging.getLogger(__name__)

LATEST_SCHEMA_VERSION = 3

MIGRATION_SCRIPTS: Dict[int, str] = {
    1: """
        PRAGMA user_version = 1;
        CREATE TABLE IF NOT EXISTS files ( id INTEGER PRIMARY KEY, message_id INTEGER NOT NULL UNIQUE, file_id TEXT NOT NULL UNIQUE, file_unique_id TEXT NOT NULL, filename TEXT, file_type TEXT NOT NULL, caption TEXT, timestamp DATETIME NOT NULL );
        CREATE TABLE IF NOT EXISTS data_store ( id INTEGER PRIMARY KEY, key TEXT NOT NULL UNIQUE, message_id INTEGER NOT NULL UNIQUE, timestamp DATETIME NOT NULL );
        CREATE INDEX IF NOT EXISTS idx_files_filename ON files (filename);
        CREATE INDEX IF NOT EXISTS idx_files_caption ON files (caption);
    """,
    2: """
        PRAGMA user_version = 2;
        ALTER TABLE data_store ADD COLUMN value TEXT NOT NULL DEFAULT '';
    """,
    3: """
        PRAGMA user_version = 3;
        CREATE VIRTUAL TABLE IF NOT EXISTS files_fts USING fts5( filename, caption, content='files', content_rowid='id' );
        INSERT INTO files_fts(rowid, filename, caption) SELECT id, filename, caption FROM files;
        CREATE TRIGGER IF NOT EXISTS files_after_insert AFTER INSERT ON files BEGIN INSERT INTO files_fts(rowid, filename, caption) VALUES (new.id, new.filename, new.caption); END;
        CREATE TRIGGER IF NOT EXISTS files_after_delete AFTER DELETE ON files BEGIN INSERT INTO files_fts(files_fts, rowid, filename, caption) VALUES ('delete', old.id, old.filename, old.caption); END;
        CREATE TRIGGER IF NOT EXISTS files_after_update AFTER UPDATE ON files BEGIN INSERT INTO files_fts(files_fts, rowid, filename, caption) VALUES ('delete', old.id, old.filename, old.caption); INSERT INTO files_fts(rowid, filename, caption) VALUES (new.id, new.filename, new.caption); END;
    """
}


class DatabaseManager:
    """Manages all interactions with the SQLite database, including migrations."""

    def __init__(self, db_path: Union[str, Path]):
        self._db_path = Path(db_path)
        self._connection: Optional[aiosqlite.Connection] = None
        logger.info(f"DatabaseManager initialized for path: {self._db_path}")

    async def _get_connection(self) -> aiosqlite.Connection:
        if self._connection is None:
            self._db_path.parent.mkdir(parents=True, exist_ok=True)
            self._connection = await aiosqlite.connect(self._db_path)
            self._connection.row_factory = aiosqlite.Row
            logger.info(f"Database connection established to {self._db_path}")
        return self._connection

    async def initialize(self):
        conn = await self._get_connection()
        await conn.execute("PRAGMA foreign_keys = ON")
        cursor = await conn.execute("PRAGMA user_version")
        current_version = (await cursor.fetchone())[0]
        logger.info(f"DB version: {current_version}. Target version: {LATEST_SCHEMA_VERSION}.")
        if current_version < LATEST_SCHEMA_VERSION:
            await self._run_migrations(conn, current_version)

    async def _run_migrations(self, conn: aiosqlite.Connection, current_version: int):
        logger.info("Running migrations...")
        for version in range(current_version + 1, LATEST_SCHEMA_VERSION + 1):
            if version in MIGRATION_SCRIPTS:
                logger.info(f"Applying migration to version {version}...")
                try:
                    await conn.executescript(MIGRATION_SCRIPTS[version])
                    await conn.commit()
                except Exception as e:
                    logger.error(f"Migration to version {version} failed: {e}", exc_info=True)
                    await conn.rollback()
                    raise RuntimeError(f"DB migration to version {version} failed.")
        logger.info("Migrations applied successfully.")

    async def close(self):
        if self._connection:
            await self._connection.close()
            self._connection = None
            logger.info(f"Database connection closed.")

    # --- File Operations ---
    async def add_file(self, message_id: int, file_id: str, file_unique_id: str, file_type: str, filename: Optional[str], caption: Optional[str]) -> Optional[int]:
        # Unchanged
        conn = await self._get_connection()
        try:
            cursor = await conn.execute("INSERT INTO files (message_id, file_id, file_unique_id, file_type, filename, caption, timestamp) VALUES (?, ?, ?, ?, ?, ?, ?)", (message_id, file_id, file_unique_id, file_type, filename, caption, datetime.utcnow()))
            await conn.commit()
            return cursor.lastrowid
        except aiosqlite.IntegrityError:
            logger.warning(f"File with file_id={file_id} or message_id={message_id} already exists. Skipping.")
            return None

    # --- MODIFIED: Added sanitization for FTS5 query ---
    async def find_files(self, query: str, limit: int = 20) -> List[aiosqlite.Row]:
        conn = await self._get_connection()

        # Sanitize the query to make it safe for FTS5
        # This replaces any non-alphanumeric characters (and not spaces) with a space.
        # "report-2023.pdf" becomes "report 2023 pdf"
        sanitized_query = re.sub(r'[^\w\s]+', ' ', query).strip()

        if not sanitized_query:
            cursor = await conn.execute("SELECT * FROM files ORDER BY timestamp DESC LIMIT ?", (limit,))
        else:
            # Pass the clean, sanitized query to the MATCH operator
            cursor = await conn.execute(
                """
                SELECT f.* FROM files_fts ft
                                    JOIN files f ON ft.rowid = f.id
                WHERE ft.files_fts MATCH ?
                ORDER BY rank
                    LIMIT ?
                """,
                (sanitized_query, limit)
            )
        return await cursor.fetchall()

    async def get_file_by_ref(self, file_ref: Union[int, str]) -> Optional[aiosqlite.Row]:
        # Unchanged
        conn = await self._get_connection()
        query = "SELECT * FROM files WHERE id = ?" if isinstance(file_ref, int) else "SELECT * FROM files WHERE file_id = ?"
        cursor = await conn.execute(query, (file_ref,))
        return await cursor.fetchone()

    async def delete_file_by_message_id(self, message_id: int) -> bool:
        # Unchanged
        conn = await self._get_connection()
        cursor = await conn.execute("DELETE FROM files WHERE message_id = ?", (message_id,))
        await conn.commit()
        return cursor.rowcount > 0

    # --- Key-Value Operations (unchanged) ---
    async def add_data(self, key: str, value: str, message_id: int) -> int:
        conn = await self._get_connection()
        cursor = await conn.execute("INSERT INTO data_store (key, value, message_id, timestamp) VALUES (?, ?, ?, ?)", (key, value, message_id, datetime.utcnow()))
        await conn.commit()
        return cursor.lastrowid

    async def get_data_by_key(self, key: str) -> Optional[aiosqlite.Row]:
        conn = await self._get_connection()
        cursor = await conn.execute("SELECT value FROM data_store WHERE key = ?", (key,))
        return await cursor.fetchone()

    async def delete_data_by_message_id(self, message_id: int) -> bool:
        conn = await self._get_connection()
        cursor = await conn.execute("DELETE FROM data_store WHERE message_id = ?", (message_id,))
        await conn.commit()
        return cursor.rowcount > 0
