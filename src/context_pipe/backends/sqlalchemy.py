"""SQL database storage."""

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Column,
    DateTime,
    Engine,
    Index,
    Insert,
    Integer,
    MetaData,
    Select,
    String,
    Table,
    Update,
    select,
)
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine

from context_pipe.backends.base import AbstractBackend
from context_pipe.schemas import ConversationInfo

metadata = MetaData()

# ponytail: one JSON document per conversation, rewritten on every save. Move messages to
# their own table if conversations reach thousands of messages.
conversations_table = Table(
    "context_pipe_conversations",
    metadata,
    Column("id", String(255), primary_key=True),
    Column("version", Integer, nullable=False),
    Column("user_id", String(255)),
    Column("data", JSON, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
    Index("ix_context_pipe_conversations_user_id_updated_at", "user_id", "updated_at"),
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
            **options: `user_id`, `compact_engine` and `token_counter`; see `AbstractBackend`.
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
        values = {
            "version": data["version"],
            "user_id": data["user_id"],
            "data": data,
            "created_at": datetime.fromisoformat(data["created_at"]),
            "updated_at": datetime.fromisoformat(data["updated_at"]),
        }
        if expected_version == 0:
            return conversations_table.insert().values(id=data["id"], **values)
        table = conversations_table
        return table.update().where(table.c.id == data["id"], table.c.version == expected_version).values(**values)

    @staticmethod
    def _list_statement(user_id: str, limit: int, offset: int) -> Select[Any]:
        columns = conversations_table.c
        return (
            select(columns.id, columns.created_at, columns.updated_at)
            .where(columns.user_id == user_id)
            .order_by(columns.updated_at.desc())
            .limit(limit)
            .offset(offset)
        )

    @staticmethod
    def _info(user_id: str, row: Any) -> ConversationInfo:
        return ConversationInfo(row.id, user_id, _as_utc(row.created_at), _as_utc(row.updated_at))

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

    def _list(self, user_id: str, limit: int, offset: int) -> list[ConversationInfo]:
        with self._sync.connect() as connection:
            rows = connection.execute(self._list_statement(user_id, limit, offset)).all()
        return [self._info(user_id, row) for row in rows]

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

    async def _alist(self, user_id: str, limit: int, offset: int) -> list[ConversationInfo]:
        async with self._async.connect() as connection:
            rows = (await connection.execute(self._list_statement(user_id, limit, offset))).all()
        return [self._info(user_id, row) for row in rows]


def _as_utc(value: datetime) -> datetime:
    """Return the time in UTC. Some databases drop the timezone of the stored UTC time."""
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


__all__ = ["SQLAlchemyBackend", "conversations_table", "metadata"]
