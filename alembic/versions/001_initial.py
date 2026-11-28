"""Initial schema: airlines, programs, routes, users, subscriptions, notifications_log.

Revision ID: 0001
Revises: -
Create Date: 2026-11-28
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

#: JSONB on PostgreSQL; falls back to JSON so tests can run the migration on SQLite.
JsonType = sa.JSON().with_variant(JSONB(), "postgresql")


def upgrade() -> None:
    op.create_table(
        "airlines",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("iata", sa.String(2), nullable=False),
        sa.Column("icao", sa.String(3), nullable=False),
        sa.Column("subsidies_page_url", sa.Text(), nullable=False),
        sa.Column("booking_url_pattern", sa.Text(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default="true"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )

    op.create_table(
        "programs",
        sa.Column("code", sa.String(48), primary_key=True),
        sa.Column("title", sa.String(256), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("eligible_categories", JsonType, nullable=False, server_default="[]"),
    )

    op.create_table(
        "routes",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "airline_id",
            sa.String(32),
            sa.ForeignKey("airlines.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "program_code",
            sa.String(48),
            sa.ForeignKey("programs.code", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("origin_iata", sa.CHAR(3), nullable=False),
        sa.Column("origin_name", sa.String(128), nullable=False),
        sa.Column("destination_iata", sa.CHAR(3), nullable=False),
        sa.Column("destination_name", sa.String(128), nullable=False),
        sa.Column("max_price_rub", sa.Integer(), nullable=False),
        sa.Column("transfer", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("transfer_via", JsonType, nullable=False, server_default="[]"),
        sa.Column("season_periods", JsonType, nullable=False, server_default="[]"),
        sa.Column("eligibility", JsonType, nullable=False, server_default="[]"),
        sa.Column("source_url", sa.Text(), nullable=True),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default="true"),
        sa.UniqueConstraint(
            "airline_id",
            "program_code",
            "origin_iata",
            "destination_iata",
            name="uq_routes_natural_key",
        ),
        sa.CheckConstraint("max_price_rub > 0", name="ck_routes_price_positive"),
    )
    op.create_index(
        "ix_routes_search", "routes", ["origin_iata", "destination_iata", "is_active"]
    )
    op.create_index(
        "ix_routes_airline_program", "routes", ["airline_id", "program_code"]
    )

    op.create_table(
        "users",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("telegram_id", sa.BigInteger(), nullable=False, unique=True),
        sa.Column("username", sa.String(64), nullable=True),
        sa.Column("first_name", sa.String(128), nullable=True),
        sa.Column("language_code", sa.String(8), nullable=False, server_default="ru"),
        sa.Column("is_blocked", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )

    op.create_table(
        "subscriptions",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("origin_iata", sa.CHAR(3), nullable=False),
        sa.Column("destination_iata", sa.CHAR(3), nullable=False),
        sa.Column(
            "program_code",
            sa.String(48),
            sa.ForeignKey("programs.code", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("max_price_rub", sa.Integer(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default="true"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("deactivated_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint(
            "user_id",
            "origin_iata",
            "destination_iata",
            "program_code",
            name="uq_subscriptions_unique",
        ),
        sa.CheckConstraint("origin_iata <> destination_iata", name="ck_subscription_cities"),
    )
    op.create_index(
        "ix_subscriptions_user", "subscriptions", ["user_id", "is_active"]
    )
    op.create_index(
        "ix_subscriptions_match",
        "subscriptions",
        ["origin_iata", "destination_iata", "is_active"],
    )

    op.create_table(
        "notifications_log",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "subscription_id",
            sa.Integer(),
            sa.ForeignKey("subscriptions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "route_id",
            sa.Integer(),
            sa.ForeignKey("routes.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("dedup_key", sa.String(128), nullable=False, unique=True),
        sa.Column("status", sa.String(16), nullable=False, server_default="sent"),
        sa.Column("error_detail", sa.Text(), nullable=True),
        sa.Column("sent_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )


def downgrade() -> None:
    op.drop_table("notifications_log")
    op.drop_table("subscriptions")
    op.drop_table("users")
    op.drop_index("ix_routes_airline_program", table_name="routes")
    op.drop_index("ix_routes_search", table_name="routes")
    op.drop_table("routes")
    op.drop_table("programs")
    op.drop_table("airlines")
