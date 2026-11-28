-- 001_initial.sql — reference DDL for PostgreSQL 16.
--
-- This file is the human-readable source of truth for the schema. The applied
-- version is the Alembic migration in alembic/versions/001_initial.py, which
-- produces the identical schema. Run manually only when Alembic is not used:
--     psql -f migrations/001_initial.sql

BEGIN;

-- ---------------------------------------------------------------- airlines --
CREATE TABLE IF NOT EXISTS airlines (
    id                  VARCHAR(32)  PRIMARY KEY,
    name                VARCHAR(128) NOT NULL,
    iata                CHAR(2)      NOT NULL,
    icao                CHAR(3)      NOT NULL,
    subsidies_page_url  TEXT         NOT NULL,
    booking_url_pattern TEXT,
    is_active           BOOLEAN      NOT NULL DEFAULT TRUE,
    created_at          TIMESTAMPTZ  NOT NULL DEFAULT now(),
    updated_at          TIMESTAMPTZ  NOT NULL DEFAULT now()
);

-- ---------------------------------------------------------------- programs --
CREATE TABLE IF NOT EXISTS programs (
    code                VARCHAR(48)  PRIMARY KEY,
    title               VARCHAR(256) NOT NULL,
    description         TEXT         NOT NULL DEFAULT '',
    eligible_categories JSONB        NOT NULL DEFAULT '[]'::jsonb
);

-- ------------------------------------------------------------------ routes --
CREATE TABLE IF NOT EXISTS routes (
    id               SERIAL        PRIMARY KEY,
    airline_id       VARCHAR(32)   NOT NULL REFERENCES airlines (id) ON DELETE CASCADE,
    program_code     VARCHAR(48)   NOT NULL REFERENCES programs (code) ON DELETE RESTRICT,
    origin_iata      CHAR(3)       NOT NULL,
    origin_name      VARCHAR(128)  NOT NULL,
    destination_iata CHAR(3)       NOT NULL,
    destination_name VARCHAR(128)  NOT NULL,
    max_price_rub    INTEGER,      -- NULL: route declared without published price (S7)
    transfer         BOOLEAN       NOT NULL DEFAULT FALSE,
    transfer_via     JSONB         NOT NULL DEFAULT '[]'::jsonb,
    season_periods   JSONB         NOT NULL DEFAULT '[]'::jsonb,
    eligibility      JSONB         NOT NULL DEFAULT '[]'::jsonb,
    source_url       TEXT,
    first_seen_at    TIMESTAMPTZ   NOT NULL DEFAULT now(),
    last_seen_at     TIMESTAMPTZ   NOT NULL DEFAULT now(),
    is_active        BOOLEAN       NOT NULL DEFAULT TRUE,

    CONSTRAINT uq_routes_natural_key
        UNIQUE (airline_id, program_code, origin_iata, destination_iata),
    CONSTRAINT ck_routes_price_positive CHECK (max_price_rub > 0)
);

CREATE INDEX IF NOT EXISTS ix_routes_search
    ON routes (origin_iata, destination_iata, is_active);
CREATE INDEX IF NOT EXISTS ix_routes_airline_program
    ON routes (airline_id, program_code);

-- ------------------------------------------------------------------- users --
CREATE TABLE IF NOT EXISTS users (
    id            SERIAL       PRIMARY KEY,
    telegram_id   BIGINT       NOT NULL UNIQUE,
    username      VARCHAR(64),
    first_name    VARCHAR(128),
    language_code VARCHAR(8)   NOT NULL DEFAULT 'ru',
    is_blocked    BOOLEAN      NOT NULL DEFAULT FALSE,
    created_at    TIMESTAMPTZ  NOT NULL DEFAULT now()
);

-- ------------------------------------------------------------ subscriptions --
CREATE TABLE IF NOT EXISTS subscriptions (
    id             SERIAL       PRIMARY KEY,
    user_id        INTEGER      NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    origin_iata    CHAR(3)      NOT NULL,
    destination_iata CHAR(3)    NOT NULL,
    program_code   VARCHAR(48)  REFERENCES programs (code) ON DELETE SET NULL,
    max_price_rub  INTEGER,
    is_active      BOOLEAN      NOT NULL DEFAULT TRUE,
    created_at     TIMESTAMPTZ  NOT NULL DEFAULT now(),
    deactivated_at TIMESTAMPTZ,

    -- Best-effort duplicate guard; NULL program_code stays distinct, the
    -- service layer checks for existing duplicates before insert.
    CONSTRAINT uq_subscriptions_unique
        UNIQUE (user_id, origin_iata, destination_iata, program_code),
    CONSTRAINT ck_subscription_cities CHECK (origin_iata <> destination_iata)
);

CREATE INDEX IF NOT EXISTS ix_subscriptions_user
    ON subscriptions (user_id, is_active);
CREATE INDEX IF NOT EXISTS ix_subscriptions_match
    ON subscriptions (origin_iata, destination_iata, is_active);

-- -------------------------------------------------------- notifications_log --
CREATE TABLE IF NOT EXISTS notifications_log (
    id              SERIAL       PRIMARY KEY,
    subscription_id INTEGER      NOT NULL REFERENCES subscriptions (id) ON DELETE CASCADE,
    route_id        INTEGER      NOT NULL REFERENCES routes (id) ON DELETE CASCADE,
    dedup_key       VARCHAR(128) NOT NULL UNIQUE,
    status          VARCHAR(16)  NOT NULL DEFAULT 'sent',
    error_detail    TEXT,
    sent_at         TIMESTAMPTZ  NOT NULL DEFAULT now()
);

COMMIT;
