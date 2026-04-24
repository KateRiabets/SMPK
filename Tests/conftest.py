"""
conftest.py — спільна конфігурація для всіх тестів.

Цей файл завантажується pytest автоматично перед будь-яким тестом.
Його задача — виставити змінні оточення (environment variables) ДО того,
як будь-який сервісний модуль буде імпортований.

Без цього файлу модулі (Identity.py, availability_service.py тощо) при імпорті
намагаються читати os.getenv() і отримують None — що призводить до помилок
при спробі підключитись до БД.

Всі значення тут — тестові «заглушки». Реальне підключення до БД
не відбувається, бо у тестах psycopg замінюється на AsyncMock.
"""
import os
import sys

# Додаємо батьківську папку (KPIstuff) до шляху імпорту
# щоб тести в папці Tests/ знаходили Identity.py, event_service.py тощо
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Хост і порт PostgreSQL (не використовуються реально — БД мокується)
os.environ.setdefault("PG_HOST", "localhost")
os.environ.setdefault("PG_PORT", "5432")
os.environ.setdefault("PG_USER", "postgres")
os.environ.setdefault("PG_PASSWORD", "postgres")

# Назви баз даних для кожного сервісу
os.environ.setdefault("NOTIFICATIONS_DB", "notifications_db")
os.environ.setdefault("AVAILABILITY_DB", "availability_db")
os.environ.setdefault("CONSULTATIONS_DB", "consultations_db")
os.environ.setdefault("EVENTS_DB", "events_db")
os.environ.setdefault("IDENTITY_DB", "identity_db")

# URL-адреси внутрішніх сервісів (не використовуються реально — httpx мокується)
os.environ.setdefault("IDENTITY_SERVICE_URL", "http://identity:8000")
os.environ.setdefault("AVAILABILITY_SERVICE_URL", "http://availability:8002")
os.environ.setdefault("NOTIFICATION_SERVICE_URL", "http://notification:8006")
os.environ.setdefault("INTEGRATION_SERVICE_URL", "http://integration:8004")
os.environ.setdefault("EVENT_SERVICE_URL", "http://events:8005")

# Секрет для підпису JWT токенів у тестах
# Достатньо довгий рядок щоб не було InsecureKeyLengthWarning від бібліотеки jwt
os.environ.setdefault("JWT_SECRET", "test-secret-key-that-is-long-enough-32b")

# Базова URL КПІ API та TTL кешу розкладу
os.environ.setdefault("KPI_API_BASE", "https://api.campus.kpi.ua")
os.environ.setdefault("KPI_SCHEDULE_CACHE_TTL_HOURS", "6")
