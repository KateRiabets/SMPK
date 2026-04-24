"""
Створення всіх БД і таблиць для системи KPI Department Calendar.
Запуск: python create_all_dbs.py

Вимагає змінних з .env:
  PG_HOST, PG_PORT, PG_USER, PG_PASSWORD
"""
import psycopg
from psycopg import sql
from dotenv import load_dotenv
import os

load_dotenv()

PG_HOST        = os.getenv("PG_HOST",     "localhost")
PG_PORT        = int(os.getenv("PG_PORT", 5432))
PG_USER        = os.getenv("PG_USER",     "postgres")
PG_PASSWORD    = os.getenv("PG_PASSWORD", "")
MAINTENANCE_DB = "postgres"


def connect(dbname, autocommit=True):
    return psycopg.connect(
        host=PG_HOST, port=PG_PORT,
        user=PG_USER, password=PG_PASSWORD,
        dbname=dbname, autocommit=autocommit,
    )


def db_exists(name):
    with connect(MAINTENANCE_DB) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT 1 FROM pg_database WHERE datname = %s", (name,))
            return cur.fetchone() is not None


def create_db(name):
    if db_exists(name):
        print(f"  ✓ {name} вже існує")
        return
    with connect(MAINTENANCE_DB) as conn:
        with conn.cursor() as cur:
            cur.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    print(f"  ✅ {name} створено")


def run_statements(dbname, statements):
    with connect(dbname, autocommit=False) as conn:
        with conn.cursor() as cur:
            for s in statements:
                cur.execute(s)
        conn.commit()


# ══════════════════════════════════════════════════════════
# 1. identity_db
# ══════════════════════════════════════════════════════════
def setup_identity():
    print("\n── identity_db ──────────────────────────────────────")
    create_db("identity_db")
    run_statements("identity_db", [
        """
        CREATE TABLE IF NOT EXISTS users (
            id            UUID PRIMARY KEY,
            full_name     VARCHAR(100)  NOT NULL,
            email         VARCHAR(100)  NOT NULL UNIQUE,
            password_hash VARCHAR(255),
            is_active     BOOLEAN       NOT NULL DEFAULT TRUE,
            created_at    TIMESTAMPTZ   NOT NULL DEFAULT now(),
            updated_at    TIMESTAMPTZ   NOT NULL DEFAULT now()
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS roles (
            id   SMALLINT    PRIMARY KEY,
            code VARCHAR(30) NOT NULL UNIQUE,
            name VARCHAR(100) NOT NULL
        )
        """,
        """
        INSERT INTO roles (id, code, name) VALUES
            (1, 'STU', 'student'),
            (2, 'TEA', 'teacher'),
            (3, 'ADM', 'admin')
        ON CONFLICT (id) DO NOTHING
        """,
        """
        CREATE TABLE IF NOT EXISTS groups (
            id         UUID PRIMARY KEY,
            group_name VARCHAR(20)  NOT NULL UNIQUE,
            faculty    VARCHAR(100),
            created_at TIMESTAMPTZ  DEFAULT now()
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS students (
            id                UUID PRIMARY KEY,
            user_id           UUID NOT NULL UNIQUE REFERENCES users(id),
            group_id          UUID NOT NULL REFERENCES groups(id),
            student_id_number VARCHAR(20),
            created_at        TIMESTAMPTZ DEFAULT now()
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS teachers (
            id               UUID PRIMARY KEY,
            user_id          UUID NOT NULL UNIQUE REFERENCES users(id),
            department       VARCHAR(100),
            position         VARCHAR(100),
            kpi_lecturer_id  VARCHAR(100),
            created_at       TIMESTAMPTZ DEFAULT now()
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS user_roles (
            user_id UUID     NOT NULL REFERENCES users(id),
            role_id SMALLINT NOT NULL REFERENCES roles(id),
            PRIMARY KEY (user_id, role_id)
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS teacher_subject_links (
            id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            teacher_id  UUID         NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            subject     VARCHAR(255),
            lesson_type VARCHAR(50),
            group_name  VARCHAR(50),
            url         VARCHAR(500) NOT NULL,
            created_at  TIMESTAMP    NOT NULL DEFAULT NOW(),
            UNIQUE (teacher_id, subject, lesson_type, group_name)
        )
        """,
        """
        CREATE INDEX IF NOT EXISTS idx_subject_links_teacher
            ON teacher_subject_links(teacher_id)
        """,
        """
        CREATE TABLE IF NOT EXISTS tags (
            id    UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            name  VARCHAR(100) NOT NULL UNIQUE,
            color VARCHAR(20)  NOT NULL DEFAULT '#6366F1'
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS teacher_tags (
            user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            tag_id  UUID NOT NULL REFERENCES tags(id)  ON DELETE CASCADE,
            PRIMARY KEY (user_id, tag_id)
        )
        """,
        """
        CREATE INDEX IF NOT EXISTS idx_teacher_tags_user ON teacher_tags(user_id)
        """,
        """
        CREATE INDEX IF NOT EXISTS idx_teacher_tags_tag ON teacher_tags(tag_id)
        """,
    ])
    print("  ✅ Таблиці створено")


# ══════════════════════════════════════════════════════════
# 2. consultations_db
# ══════════════════════════════════════════════════════════
def setup_consultations():
    print("\n── consultations_db ─────────────────────────────────")
    create_db("consultations_db")
    run_statements("consultations_db", [
        """
        CREATE TABLE IF NOT EXISTS slots (
            id_slot         UUID PRIMARY KEY,
            teacher_user_id UUID          NOT NULL,
            start_time      TIMESTAMPTZ   NOT NULL,
            end_time        TIMESTAMPTZ   NOT NULL,
            is_available    BOOLEAN       NOT NULL DEFAULT TRUE,
            format          VARCHAR(10)   NOT NULL DEFAULT 'offline'
                                CHECK (format IN ('offline','online')),
            location        VARCHAR(255),
            slot_type       VARCHAR(50),
            created_at      TIMESTAMPTZ   DEFAULT now()
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS requests (
            id_request        UUID PRIMARY KEY,
            student_user_id   UUID         NOT NULL,
            teacher_user_id   UUID         NOT NULL,
            slot_id           UUID         NOT NULL REFERENCES slots(id_slot),
            topic             VARCHAR(255),
            comment           TEXT,
            status            VARCHAR(20)  NOT NULL DEFAULT 'PENDING'
                                  CHECK (status IN ('PENDING','APPROVED','REJECTED','CANCELLED')),
            with_group        BOOLEAN      NOT NULL DEFAULT FALSE,
            group_name        VARCHAR(50),
            student_full_name VARCHAR(255),
            force             BOOLEAN      NOT NULL DEFAULT FALSE,
            date_request      TIMESTAMPTZ  NOT NULL DEFAULT now()
        )
        
        """,
        """
        CREATE TABLE IF NOT EXISTS request_participants (
            id              UUID PRIMARY KEY,
            request_id      UUID NOT NULL REFERENCES requests(id_request),
            student_user_id UUID NOT NULL
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS consultations (
            id_consultation  UUID PRIMARY KEY,
            id_request       UUID         NOT NULL REFERENCES requests(id_request),
            date_time        TIMESTAMPTZ,
            duration_minutes INTEGER,
            status           VARCHAR(20)  NOT NULL DEFAULT 'SCHEDULED'
                                 CHECK (status IN ('SCHEDULED','COMPLETED','CANCELLED')),
            created_at       TIMESTAMPTZ  DEFAULT now()
        )
        """,
        """
        CREATE INDEX IF NOT EXISTS idx_slots_teacher
            ON slots(teacher_user_id)
        """,
        """
        CREATE INDEX IF NOT EXISTS idx_requests_teacher
            ON requests(teacher_user_id)
        """,
        """
        CREATE INDEX IF NOT EXISTS idx_requests_student
            ON requests(student_user_id)
        """,
    ])
    print("  ✅ Таблиці створено")


# ══════════════════════════════════════════════════════════
# 3. events_db
# ══════════════════════════════════════════════════════════
def setup_events():
    print("\n── events_db ────────────────────────────────────────")
    create_db("events_db")
    run_statements("events_db", [
        """
        CREATE TABLE IF NOT EXISTS events (
            id          UUID PRIMARY KEY,
            title       VARCHAR(255) NOT NULL,
            description TEXT,
            event_type  VARCHAR(50)  NOT NULL,
            format      VARCHAR(10)  NOT NULL DEFAULT 'offline',
            start_time  TIMESTAMPTZ  NOT NULL,
            end_time    TIMESTAMPTZ,
            location    TEXT,
            created_by  UUID         NOT NULL,
            created_at  TIMESTAMPTZ  NOT NULL DEFAULT now()
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS event_invitations (
            id         UUID PRIMARY KEY,
            event_id   UUID        NOT NULL REFERENCES events(id) ON DELETE CASCADE,
            user_id    UUID        NOT NULL,
            status     VARCHAR(20) NOT NULL DEFAULT 'PENDING'
                           CHECK (status IN ('PENDING','ACCEPTED','DECLINED')),
            created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            UNIQUE (event_id, user_id)
        )
        """,
        """
        CREATE INDEX IF NOT EXISTS idx_invitations_user
            ON event_invitations(user_id)
        """,
        """
        CREATE INDEX IF NOT EXISTS idx_events_created_by
            ON events(created_by)
        """,
    ])
    print("  ✅ Таблиці створено")


# ══════════════════════════════════════════════════════════
# 4. availability_db
# ══════════════════════════════════════════════════════════
def setup_availability():
    print("\n── availability_db ──────────────────────────────────")
    create_db("availability_db")
    run_statements("availability_db", [
        """
        CREATE TABLE IF NOT EXISTS busy_slots (
            id            UUID PRIMARY KEY,
            resource_type VARCHAR(20)  NOT NULL
                              CHECK (resource_type IN ('teacher','student','group')),
            resource_id   UUID         NOT NULL,
            time_range    TSTZRANGE    NOT NULL,
            source        VARCHAR(30)  NOT NULL,
            source_ref    UUID,
            external_ref  VARCHAR(255),
            status        VARCHAR(20)  NOT NULL DEFAULT 'active'
                              CHECK (status IN ('active','inactive')),
            created_at    TIMESTAMPTZ  DEFAULT now()
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS reservations (
            id            UUID PRIMARY KEY,
            request_id    UUID         NOT NULL UNIQUE,
            resource_type VARCHAR(20)  NOT NULL
                              CHECK (resource_type IN ('teacher','student','group')),
            resource_id   UUID         NOT NULL,
            time_range    TSTZRANGE    NOT NULL,
            purpose       VARCHAR(30)  NOT NULL,
            expires_at    TIMESTAMPTZ  NOT NULL,
            created_at    TIMESTAMPTZ  DEFAULT now()
        )
        """,
    ])
    print("  ✅ Таблиці створено")


# ══════════════════════════════════════════════════════════
# 5. integration_db
# ══════════════════════════════════════════════════════════
def setup_integration():
    print("\n── integration_db ───────────────────────────────────")
    create_db("integration_db")
    run_statements("integration_db", [
        """
        CREATE TABLE IF NOT EXISTS google_accounts (
            id              UUID PRIMARY KEY,
            user_id         UUID         NOT NULL UNIQUE,
            google_email    VARCHAR(255) NOT NULL,
            access_token    TEXT         NOT NULL,
            refresh_token   TEXT         NOT NULL,
            token_expiry    TIMESTAMPTZ  NOT NULL,
            app_calendar_id VARCHAR(255),
            created_at      TIMESTAMPTZ  DEFAULT now(),
            updated_at      TIMESTAMPTZ  DEFAULT now()
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS calendars (
            id                   UUID PRIMARY KEY,
            account_id           UUID         NOT NULL
                                     REFERENCES google_accounts(id) ON DELETE CASCADE,
            google_calendar_id   VARCHAR(255) NOT NULL,
            summary              VARCHAR(255),
            selected_for_freebusy BOOLEAN     DEFAULT TRUE,
            is_primary           BOOLEAN      DEFAULT FALSE
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS external_event_links (
            id                 UUID PRIMARY KEY,
            internal_type      VARCHAR(50)  NOT NULL
                                   CHECK (internal_type IN ('event','consultation')),
            internal_id        UUID         NOT NULL,
            user_id            UUID         NOT NULL,
            google_calendar_id VARCHAR(255) NOT NULL,
            external_id        VARCHAR(255) NOT NULL,
            external_url       TEXT,
            created_at         TIMESTAMPTZ  DEFAULT now(),
            updated_at         TIMESTAMPTZ  DEFAULT now()
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS kpi_schedule_cache (
            id            UUID PRIMARY KEY,
            resource_type VARCHAR(20)  NOT NULL
                              CHECK (resource_type IN ('group','teacher')),
            resource_id   VARCHAR(100) NOT NULL,
            week_start    TIMESTAMPTZ  NOT NULL,
            data          JSONB        NOT NULL,
            fetched_at    TIMESTAMPTZ  DEFAULT now(),
            UNIQUE (resource_type, resource_id, week_start)
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS watch_channels (
            id                 UUID PRIMARY KEY,
            account_id         UUID         NOT NULL
                                   REFERENCES google_accounts(id) ON DELETE CASCADE,
            google_calendar_id VARCHAR(255) NOT NULL,
            channel_id         VARCHAR(255) NOT NULL UNIQUE,
            resource_id        VARCHAR(255),
            expiration         TIMESTAMPTZ  NOT NULL,
            is_active          BOOLEAN      DEFAULT TRUE
        )
        """,
        """
        CREATE INDEX IF NOT EXISTS idx_kpi_cache_lookup
            ON kpi_schedule_cache(resource_type, resource_id, week_start)
        """,
    ])
    print("  ✅ Таблиці створено")


# ══════════════════════════════════════════════════════════
# MAIN
# ══════════════════════════════════════════════════════════
# ══════════════════════════════════════════════════════════
# 6. notifications_db
# ══════════════════════════════════════════════════════════
def setup_notifications():
    print("\n── notifications_db ─────────────────────────────────")
    create_db("notifications_db")
    run_statements("notifications_db", [
        """
        CREATE TABLE IF NOT EXISTS notifications (
            id         UUID PRIMARY KEY,
            user_id    UUID         NOT NULL,
            type       VARCHAR(50)  NOT NULL,
            title      VARCHAR(255) NOT NULL,
            body       TEXT,
            link_type  VARCHAR(50),
            link_id    VARCHAR(255),
            is_read    BOOLEAN      NOT NULL DEFAULT FALSE,
            created_at TIMESTAMPTZ  NOT NULL DEFAULT now()
        )
        """,
        """
        CREATE INDEX IF NOT EXISTS idx_notif_user
            ON notifications(user_id, is_read)
        """,
    ])
    print("  ✅ Таблиці створено")


# ══════════════════════════════════════════════════════════
# 6. notifications_db
# ══════════════════════════════════════════════════════════
def setup_notifications():
    print("\n── notifications_db ─────────────────────────────────")
    create_db("notifications_db")
    run_statements("notifications_db", [
        """
        CREATE TABLE IF NOT EXISTS notifications (
            id         UUID PRIMARY KEY,
            user_id    UUID         NOT NULL,
            type       VARCHAR(50)  NOT NULL,
            title      VARCHAR(255) NOT NULL,
            body       TEXT,
            link_type  VARCHAR(50),
            link_id    VARCHAR(255),
            is_read    BOOLEAN      NOT NULL DEFAULT FALSE,
            created_at TIMESTAMPTZ  NOT NULL DEFAULT now()
        )
        """,
        """
        CREATE INDEX IF NOT EXISTS idx_notif_user
            ON notifications(user_id, is_read)
        """,
    ])
    print("  ✅ Таблиці створено")


if __name__ == "__main__":
    print("=" * 55)
    print("  KPI Department Calendar — ініціалізація БД")
    print("=" * 55)
    print(f"  Host: {PG_HOST}:{PG_PORT}  User: {PG_USER}")

    try:
        setup_identity()
        setup_consultations()
        setup_events()
        setup_availability()
        setup_integration()
        setup_notifications()
        setup_notifications()
        print("\n" + "=" * 55)
        print("  ✅ Всі БД і таблиці готові!")
        print("=" * 55)
    except Exception as e:
        print(f"\n❌ Помилка: {e}")
        raise
