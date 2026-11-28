"""SQLAlchemy 2.0 ORM models mapped onto the domain models.

Six tables (see ``docs/er_diagram.md``):

  - ``airlines``          — static airline directory
  - ``programs``          — federal subsidy programs
  - ``routes``            — subsidized routes (the parsed snapshot)
  - ``users``             — Telegram users
  - ``subscriptions``     — user subscriptions to routes
  - ``notifications_log`` — deduplicated notification journal

JSONB-typed fields use a portable variant: ``JSONB`` on PostgreSQL, ``JSON``
elsewhere (in-memory SQLite in unit tests).
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    CHAR,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

#: JSONB on PostgreSQL, plain JSON on SQLite (unit tests).
JsonType = JSON().with_variant(JSONB(), "postgresql")


class Base(DeclarativeBase):
    """Declarative base with consistent constraint naming for Alembic."""


class AirlineModel(Base):
    __tablename__ = "airlines"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(128))
    iata: Mapped[str] = mapped_column(String(2))
    icao: Mapped[str] = mapped_column(String(3))
    subsidies_page_url: Mapped[str] = mapped_column(Text)
    booking_url_pattern: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class ProgramModel(Base):
    __tablename__ = "programs"

    code: Mapped[str] = mapped_column(String(48), primary_key=True)
    title: Mapped[str] = mapped_column(String(256))
    description: Mapped[str] = mapped_column(Text, default="")
    eligible_categories: Mapped[list[Any]] = mapped_column(JsonType, default=list)


class RouteModel(Base):
    __tablename__ = "routes"
    __table_args__ = (
        # Natural key: one row per (airline, program, origin, destination).
        # Re-parsing updates price/seasons instead of creating duplicates.
        UniqueConstraint(
            "airline_id",
            "program_code",
            "origin_iata",
            "destination_iata",
            name="uq_routes_natural_key",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    airline_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("airlines.id", ondelete="CASCADE")
    )
    program_code: Mapped[str] = mapped_column(
        String(48), ForeignKey("programs.code", ondelete="RESTRICT")
    )
    origin_iata: Mapped[str] = mapped_column(CHAR(3))
    origin_name: Mapped[str] = mapped_column(String(128))
    destination_iata: Mapped[str] = mapped_column(CHAR(3))
    destination_name: Mapped[str] = mapped_column(String(128))
    max_price_rub: Mapped[int | None] = mapped_column(Integer, nullable=True)
    transfer: Mapped[bool] = mapped_column(Boolean, default=False)
    transfer_via: Mapped[list[Any]] = mapped_column(JsonType, default=list)
    season_periods: Mapped[list[Any]] = mapped_column(JsonType, default=list)
    eligibility: Mapped[list[Any]] = mapped_column(JsonType, default=list)
    source_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    first_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")


class UserModel(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    telegram_id: Mapped[int] = mapped_column(Integer, unique=True)
    username: Mapped[str | None] = mapped_column(String(64), nullable=True)
    first_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    language_code: Mapped[str] = mapped_column(String(8), default="ru")
    is_blocked: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class SubscriptionModel(Base):
    __tablename__ = "subscriptions"
    __table_args__ = (
        # Best-effort duplicate guard. program_code is nullable ("any program"),
        # and NULLs are distinct in unique constraints, so the service layer
        # additionally checks for an existing identical subscription first.
        UniqueConstraint(
            "user_id",
            "origin_iata",
            "destination_iata",
            "program_code",
            name="uq_subscriptions_unique",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE")
    )
    origin_iata: Mapped[str] = mapped_column(CHAR(3))
    destination_iata: Mapped[str] = mapped_column(CHAR(3))
    program_code: Mapped[str | None] = mapped_column(
        String(48), ForeignKey("programs.code", ondelete="SET NULL"), nullable=True
    )
    max_price_rub: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    deactivated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class NotificationLogModel(Base):
    __tablename__ = "notifications_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    subscription_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("subscriptions.id", ondelete="CASCADE")
    )
    route_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("routes.id", ondelete="CASCADE")
    )
    dedup_key: Mapped[str] = mapped_column(String(128), unique=True)
    status: Mapped[str] = mapped_column(String(16), default="sent")
    error_detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    sent_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


__all__ = [
    "Base",
    "AirlineModel",
    "ProgramModel",
    "RouteModel",
    "UserModel",
    "SubscriptionModel",
    "NotificationLogModel",
]
