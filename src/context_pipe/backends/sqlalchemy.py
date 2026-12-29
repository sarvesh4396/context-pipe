"""SQL database storage."""

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import JSON, Column, DateTime, Engine, Insert, Integer, MetaData, String, Table, Update, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine

from context_pipe.backends.base import AbstractBackend


def _now() -> datetime:
    return datetime.now(UTC)


metadata = MetaData()

# ponytail: one JSON document per conversation, rewritten on every save. Move messages to
# their own table if conversations reach thousands of messages.
conversations_table = Table(
    "context_pipe_conversations",
    metadata,
    Column("id", String(255), primary_key=True),
    Column("version", Integer, nullable=False),
    Column("data", JSON, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False, default=_now),
    Column("updated_at", DateTime(timezone=True), nullable=False, default=_now, onupdate=_now),
)


class SQLAlchemyBackend(AbstractBackend):
    """Stores each conversation in a database row. Needs the `sqlalchemy` extra.

    Create the table once with `create_tables` or `acreate_tables`, or add this
    module's `metadata` to your migrations.
    """

    def __init__(
        self,
        engine: Engine | None = None,
        *,
        async_engine: AsyncEngine | None = None,
        conversation_id: str | None = None,
        **options: Any,
    ) -> None:
        """Set the database engines. Pass one, or both to use sync and async methods.

        Args:
            engine: Engine for the sync methods.
            async_engine: Engine for the async methods.
            conversation_id: Default conversation for all methods.
            **options: `compact_engine` and `token_counter`; see `AbstractBackend`.
        """
        if engine is None and async_engine is None:
            raise ValueError("Pass engine, async_engine or both")
        super().__init__(conversation_id, **options)
        self._sync_engine = engine
        self._async_engine = async_engine

    @property
    def _sync(self) -> Engine:
        if self._sync_engine is None:
            raise RuntimeError("Sync methods need `engine`")
        return self._sync_engine

    @property
    def _async(self) -> AsyncEngine:
        if self._async_engine is None:
            raise RuntimeError("Async methods need `async_engine`")
        return self._async_engine

    def create_tables(self) -> None:
        """Create the table if it does not exist."""
        metadata.create_all(self._sync)

    async def acreate_tables(self) -> None:
        """Create the table if it does not exist (async)."""
        async with self._async.begin() as connection:
            await connection.run_sync(metadata.create_all)

    @staticmethod
    def _write_statement(data: dict[str, Any], expected_version: int) -> Insert | Update:
        values = {"version": data["version"], "data": data}
        if expected_version == 0:
            return conversations_table.insert().values(id=data["id"], **values)
        table = conversations_table
        return table.update().where(table.c.id == data["id"], table.c.version == expected_version).values(**values)

    def _read(self, conversation_id: str) -> dict[str, Any] | None:
        query = select(conversations_table.c.data).where(conversations_table.c.id == conversation_id)
        with self._sync.connect() as connection:
            return connection.execute(query).scalar_one_or_none()

    def _write(self, data: dict[str, Any], expected_version: int) -> bool:
        try:
            with self._sync.begin() as connection:
                result = connection.execute(self._write_statement(data, expected_version))
        except IntegrityError:
            return False
        # Some drivers report no row count for inserts, but a failed insert raises instead.
        return expected_version == 0 or result.rowcount == 1

    def _delete(self, conversation_id: str) -> None:
        with self._sync.begin() as connection:
            connection.execute(conversations_table.delete().where(conversations_table.c.id == conversation_id))

    async def _aread(self, conversation_id: str) -> dict[str, Any] | None:
        query = select(conversations_table.c.data).where(conversations_table.c.id == conversation_id)
        async with self._async.connect() as connection:
            return (await connection.execute(query)).scalar_one_or_none()

    async def _awrite(self, data: dict[str, Any], expected_version: int) -> bool:
        try:
            async with self._async.begin() as connection:
                result = await connection.execute(self._write_statement(data, expected_version))
        except IntegrityError:
            return False
        # Some drivers report no row count for inserts, but a failed insert raises instead.
        return expected_version == 0 or result.rowcount == 1

    async def _adelete(self, conversation_id: str) -> None:
        async with self._async.begin() as connection:
            await connection.execute(conversations_table.delete().where(conversations_table.c.id == conversation_id))


__all__ = ["SQLAlchemyBackend", "conversations_table", "metadata"]
