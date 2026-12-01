"""Memoria conversacional en un archivo SQLite local (`astromesh[sqlite]`).

Para runtimes de un solo usuario (Orrery) que no tienen un Redis a mano. Las
sesiones se separan por `session_id`; varios agentes pueden compartir el archivo.
"""

import asyncio
import json
from datetime import datetime
from pathlib import Path

import aiosqlite

from astromesh.core.memory import ConversationBackend, ConversationTurn


class SQLiteConversationBackend(ConversationBackend):
    """Historial y resúmenes por sesión en SQLite.

    La conexión se abre sola en el primer uso (el `MemoryManager` no llama
    `initialize()` en el backend conversacional) y `close()` la cierra; una
    llamada posterior la vuelve a abrir. Cerrarla importa: el hilo de aiosqlite
    no es daemon y deja vivo al proceso. No hay TTL: el archivo guarda la
    conversación hasta que se borra o se llama `clear()`.
    """

    def __init__(self, db_path: str):
        self._db_path = db_path
        self._db: aiosqlite.Connection | None = None
        self._abriendo = asyncio.Lock()

    async def _conexion(self) -> aiosqlite.Connection:
        if self._db is None:
            async with self._abriendo:
                if self._db is None:
                    await self.initialize()
        return self._db

    async def close(self) -> None:
        db, self._db = self._db, None
        if db is not None:
            await db.close()

    async def initialize(self):
        if self._db is not None:
            return
        if self._db_path != ":memory:":
            Path(self._db_path).parent.mkdir(parents=True, exist_ok=True)
        db = await aiosqlite.connect(self._db_path, timeout=30)
        # Varios agentes del mismo runtime escriben el mismo archivo.
        if self._db_path != ":memory:":
            await db.execute("PRAGMA journal_mode=WAL")
        await db.execute(
            "CREATE TABLE IF NOT EXISTS conversations ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "session_id TEXT, "
            "role TEXT, "
            "content TEXT, "
            "metadata TEXT, "
            "token_count INTEGER, "
            "timestamp TEXT"
            ")"
        )
        await db.execute(
            "CREATE INDEX IF NOT EXISTS conversations_session ON conversations (session_id, id)"
        )
        await db.execute(
            "CREATE TABLE IF NOT EXISTS summaries (session_id TEXT PRIMARY KEY, summary TEXT)"
        )
        await db.commit()
        # Recién ahora: el atajo de `_conexion` no ve una conexión sin tablas.
        self._db = db

    async def save_turn(self, session_id, turn):
        db = await self._conexion()
        await db.execute(
            "INSERT INTO conversations (session_id, role, content, metadata, token_count, timestamp) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (
                session_id,
                turn.role,
                turn.content,
                json.dumps(turn.metadata),
                turn.token_count,
                turn.timestamp.isoformat(),
            ),
        )
        await db.commit()

    async def get_history(self, session_id, limit=50):
        db = await self._conexion()
        cursor = await db.execute(
            "SELECT role, content, metadata, token_count, timestamp "
            "FROM conversations WHERE session_id = ? ORDER BY id DESC LIMIT ?",
            (session_id, limit),
        )
        rows = await cursor.fetchall()
        rows.reverse()
        return [
            ConversationTurn(
                role=row[0],
                content=row[1],
                timestamp=datetime.fromisoformat(row[4]),
                metadata=json.loads(row[2]) if row[2] else {},
                token_count=row[3] or 0,
            )
            for row in rows
        ]

    async def clear(self, session_id):
        db = await self._conexion()
        await db.execute("DELETE FROM conversations WHERE session_id = ?", (session_id,))
        await db.execute("DELETE FROM summaries WHERE session_id = ?", (session_id,))
        await db.commit()

    async def get_summary(self, session_id):
        db = await self._conexion()
        cursor = await db.execute(
            "SELECT summary FROM summaries WHERE session_id = ?", (session_id,)
        )
        row = await cursor.fetchone()
        return row[0] if row else None

    async def save_summary(self, session_id, summary):
        db = await self._conexion()
        await db.execute(
            "INSERT OR REPLACE INTO summaries (session_id, summary) VALUES (?, ?)",
            (session_id, summary),
        )
        await db.commit()
