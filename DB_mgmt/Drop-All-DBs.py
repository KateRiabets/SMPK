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

DBS = [
    "identity_db",
    "consultations_db",
    "events_db",
    "availability_db",
    "integration_db",
    "notifications_db",
]


def connect(dbname):
    return psycopg.connect(
        host=PG_HOST, port=PG_PORT,
        user=PG_USER, password=PG_PASSWORD,
        dbname=dbname, autocommit=True,
    )


def db_exists(name):
    with connect(MAINTENANCE_DB) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT 1 FROM pg_database WHERE datname = %s", (name,))
            return cur.fetchone() is not None


def drop_db(name):
    if not db_exists(name):
        print(f"  ✓ {name} не існує — пропускаємо")
        return
    with connect(MAINTENANCE_DB) as conn:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT pg_terminate_backend(pid)
                FROM pg_stat_activity
                WHERE datname = %s AND pid <> pg_backend_pid()
            """, (name,))
            cur.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(name)))
    print(f"  🗑  {name} видалено")


def print_menu():
    print("\n" + "=" * 55)
    print("  KPI Department Calendar — видалення БД")
    print("=" * 55)
    print(f"  Host: {PG_HOST}:{PG_PORT}  User: {PG_USER}\n")
    print("  Оберіть що видалити:\n")
    print("  1 — Всі БД")
    for i, db in enumerate(DBS, start=2):
        exists = "✓" if db_exists(db) else "✗"
        print(f"  {i} — {db} [{exists}]")
    print("  0 — Вийти\n")


if __name__ == "__main__":
    print_menu()
    choice = input("  Ваш вибір: ").strip()

    if choice == "0":
        print("Скасовано.")
        raise SystemExit(0)

    if choice == "1":
        to_drop = DBS
    elif choice.isdigit() and 2 <= int(choice) <= len(DBS) + 1:
        to_drop = [DBS[int(choice) - 2]]
    else:
        print("Невірний вибір.")
        raise SystemExit(1)

    print(f"\n  Буде видалено: {', '.join(to_drop)}")
    confirm = input("  Підтвердити? (yes/no): ").strip().lower()

    if confirm != "yes":
        print("Скасовано.")
        raise SystemExit(0)

    print()
    for db in to_drop:
        drop_db(db)

    print("\n" + "=" * 55)
    print("  ✅ Готово!")
    print("=" * 55)