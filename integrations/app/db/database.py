# import psycopg
# from app.core.config import settings
# from pathlib import Path
# from dotenv import load_dotenv

# # Шлях до .env
# ENV_PATH = Path(__file__).resolve().parents[3] / ".env"
# load_dotenv(ENV_PATH)


# def get_connection(autocommit=False):
#     return psycopg.connect(
#         settings.DATABASE_URL,
#         autocommit=autocommit,
#     )
import psycopg
from app.core.config import settings


def get_connection(autocommit=False):
    # Повертає корутину для async with await get_connection()
    return psycopg.AsyncConnection.connect(
        settings.DATABASE_URL,
        autocommit=autocommit,
    )