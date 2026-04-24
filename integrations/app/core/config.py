from pydantic_settings import BaseSettings
from pathlib import Path

ENV_PATH = Path(__file__).resolve().parents[3] / ".env"

class Settings(BaseSettings):
    DATABASE_URL: str = "postgresql://integration_user:password@localhost/integration_db"

    GOOGLE_CLIENT_ID: str = ""
    GOOGLE_CLIENT_SECRET: str = ""
    GOOGLE_REDIRECT_URI: str = "http://localhost:8004/api/v1/google/auth/callback"
    GOOGLE_SCOPES: list[str] = [
        "https://www.googleapis.com/auth/calendar",
        "https://www.googleapis.com/auth/calendar.events",
        "openid",
        "email",
    ]

    KPI_API_BASE: str = "https://api.campus.kpi.ua"
    KPI_SCHEDULE_CACHE_TTL_HOURS: int = 6

    SERVICE_PUBLIC_URL: str = "http://localhost:8004"

    class Config:
        env_file = str(ENV_PATH)
        extra = "ignore"


settings = Settings()
