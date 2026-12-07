import uuid
from abc import ABCMeta

from sqlalchemy import BigInteger, Integer, Uuid
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class CombinedMeta(type(DeclarativeBase), ABCMeta):  # type: ignore[misc]
    """Metaclass that combines DeclarativeBase and ABCMeta."""

    pass


class Base(DeclarativeBase, metaclass=CombinedMeta):
    """Base class for SQLAlchemy models."""

    __abstract__ = True

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True, autoincrement=True)


class BaseLarge(DeclarativeBase, metaclass=CombinedMeta):
    """Base class for SQLAlchemy models with a bigint primary key."""

    __abstract__ = True

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, index=True, autoincrement=True)


class BaseUUID(DeclarativeBase, metaclass=CombinedMeta):
    """Base class for SQLAlchemy models with a UUID primary key."""

    __abstract__ = True

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, index=True, default=uuid.uuid4)
