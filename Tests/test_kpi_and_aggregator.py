"""
KPI Schedule Service (integrations/app/services/kpi_schedule.py):
  - отримання розкладу груп і викладачів з КПІ API
  - кешування розкладу в PostgreSQL
  - extract_busy_slots() — перетворення розкладу в список зайнятих проміжків

Aggregator / BFF (aggregator.py):
  - proxy() — проксі-функція що пересилає запити до внутрішніх сервісів
  - get_current_user_id() — витягує user_id з JWT токена в Authorization заголовку

Стратегія тестування:
  - extract_busy_slots() тестується як чиста функція (без мережі і БД)
  - proxy() тестується з мок httpx.AsyncClient
  - JWT перевіряється безпосередньо через функцію get_current_user_id()
  - Модулі завантажуються динамічно (importlib) бо мають залежності
    від app.core.config і app.db.database які не доступні поза integrations/
"""
import pytest
import sys
import os
import importlib
import importlib.util



ROOT = os.path.normpath(os.path.join(os.path.dirname(__file__), ".."))
_kpi_candidate = os.path.join(ROOT, "integrations", "app", "services", "kpi_schedule.py")
_kpi_uploads   = os.path.join("/mnt/user-data/uploads", "kpi_schedule.py")
KPI_SERVICE_PATH = _kpi_candidate if os.path.exists(_kpi_candidate) else _kpi_uploads

_agg_candidate = os.path.join(ROOT, "aggregator.py")
_agg_uploads   = os.path.join("/mnt/user-data/uploads", "aggregator.py")
AGG_PATH = _agg_candidate if os.path.exists(_agg_candidate) else _agg_uploads

from unittest.mock import AsyncMock, MagicMock, patch
from datetime import datetime, timezone, timedelta


# ─────────────────────────────────────────────────────────────────────────────
# Завантаження модулів з підміною залежностей
# ─────────────────────────────────────────────────────────────────────────────

def _load_kpi_service_module():
    cache_key = "kpi_schedule_svc_tests"
    if cache_key in sys.modules:
        return sys.modules[cache_key]

    fake_settings = MagicMock()
    fake_settings.KPI_API_BASE = "https://api.campus.kpi.ua"
    fake_settings.KPI_SCHEDULE_CACHE_TTL_HOURS = 6

    fake_config_mod = MagicMock()
    fake_config_mod.settings = fake_settings
    fake_db_mod = MagicMock()
    fake_db_mod.get_connection = AsyncMock()

    saved = {}
    for k in ("app.core.config", "app.db.database"):
        saved[k] = sys.modules.get(k)
        sys.modules[k] = fake_config_mod if "config" in k else fake_db_mod

    spec = importlib.util.spec_from_file_location(cache_key, KPI_SERVICE_PATH)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[cache_key] = mod
    spec.loader.exec_module(mod)

    for k, v in saved.items():
        if v is None:
            sys.modules.pop(k, None)
        else:
            sys.modules[k] = v
    return mod


def _make_kpi_svc():
    return _load_kpi_service_module().KpiScheduleService()


def _make_schedule(day_name, time_str, subject_name):
    return {
        "scheduleFirstWeek": [
            {"day": day_name, "pairs": [{"time": time_str, "name": subject_name}]}
        ],
        "scheduleSecondWeek": []
    }


def _load_aggregator():
    path = AGG_PATH
    cache_key = "aggregator_tests"
    if cache_key in sys.modules:
        return sys.modules[cache_key]
    with patch("dotenv.load_dotenv"):
        spec = importlib.util.spec_from_file_location(cache_key, path)
        mod = importlib.util.module_from_spec(spec)
        sys.modules[cache_key] = mod
        spec.loader.exec_module(mod)
    return mod


# ─────────────────────────────────────────────────────────────────────────────
# KPI розклад 
# ─────────────────────────────────────────────────────────────────────────────

class TestKpiScheduleExtractBusySlots:

    def test_extract_busy_slots_known_time(self):
        """
        Пара з відомим часом (08:30) коректно конвертується
        """
        svc = _make_kpi_svc()
        monday = datetime(2026, 4, 13, 0, 0, 0)  # Понеділок
        slots = svc.extract_busy_slots(_make_schedule("Пн", "08:30", "Математика"), monday)
        assert len(slots) == 1
        assert slots[0]["summary"] == "Математика"
        assert slots[0]["start"].hour == 8 and slots[0]["start"].minute == 30
        assert slots[0]["end"].hour == 10 and slots[0]["end"].minute == 5

    def test_extract_busy_slots_unknown_time_skipped(self):
        """
        Пара з часом що не входить до стандартного розкладу 
        (наприклад 09:00 замість 08:30) ігнорується
        """
        svc = _make_kpi_svc()
        monday = datetime(2026, 4, 13, 0, 0, 0)
        slots = svc.extract_busy_slots(_make_schedule("Пн", "09:00", "Фізика"), monday)
        assert len(slots) == 0  

    def test_extract_busy_slots_multiple_days(self):
        """
        Перевіряє що пари в різні дні тижня коректно прив'язуються до дат
        """
        svc = _make_kpi_svc()
        monday = datetime(2026, 4, 13, 0, 0, 0)
        schedule = {
            "scheduleFirstWeek": [
                {"day": "Пн", "pairs": [{"time": "08:30", "name": "А"}]},
                {"day": "Вт", "pairs": [{"time": "10:25", "name": "Б"}]},
            ],
            "scheduleSecondWeek": []
        }
        slots = svc.extract_busy_slots(schedule, monday)
        assert len(slots) == 2
        days = {s["start"].weekday() for s in slots}
        assert 0 in days and 1 in days  # Пн і Вт

    def test_extract_busy_slots_empty_schedule(self):
        """
        Порожній розклад (наприклад якщо КПІ API повернув {})
        призводить до порожнього списку зайнятості без помилок
        """
        svc = _make_kpi_svc()
        monday = datetime(2026, 4, 13, 0, 0, 0)
        assert svc.extract_busy_slots({}, monday) == []

    def test_extract_busy_slots_all_valid_times(self):
        """
        Всі 6 стандартних часів початку пар у КПІ розпізнаються коректно
        """
        svc = _make_kpi_svc()
        monday = datetime(2026, 4, 13, 0, 0, 0)
        valid_times = ["08:30", "10:25", "12:20", "14:15", "16:10", "18:05"]
        schedule = {
            "scheduleFirstWeek": [
                {"day": "Пн", "pairs": [{"time": t, "name": f"Пара {t}"} for t in valid_times]}
            ],
            "scheduleSecondWeek": []
        }
        assert len(svc.extract_busy_slots(schedule, monday)) == len(valid_times)

    def test_extract_busy_slots_pair_without_time_skipped(self):
        """
        Пара без поля time (або з порожнім рядком) ігнорується
        """
        svc = _make_kpi_svc()
        monday = datetime(2026, 4, 13, 0, 0, 0)
        schedule = {
            "scheduleFirstWeek": [
                {"day": "Пн", "pairs": [{"time": "", "name": "БезЧасу"}]}
            ],
            "scheduleSecondWeek": []
        }
        assert svc.extract_busy_slots(schedule, monday) == []

    def test_end_times_mapping_correct(self):
        """
        Перевіряє правильність маппінгу час початку - час кінця для кожної пари
        """
        svc = _make_kpi_svc()
        monday = datetime(2026, 4, 13, 0, 0, 0)
        # Словник: час_початку → (година_кінця, хвилина_кінця)
        expected = {
            "08:30": (10, 5), "10:25": (12, 0), "12:20": (13, 55),
            "14:15": (15, 50), "16:10": (17, 45), "18:05": (19, 40),
        }
        for start_t, (eh, em) in expected.items():
            slots = svc.extract_busy_slots(_make_schedule("Пн", start_t, "X"), monday)
            assert slots[0]["end"].hour == eh and slots[0]["end"].minute == em, \
                f"Невірний час кінця для початку {start_t}"


# ─────────────────────────────────────────────────────────────────────────────
# Aggregator 
# ─────────────────────────────────────────────────────────────────────────────

class TestAggregatorProxy:

    @pytest.mark.asyncio
    async def test_proxy_returns_json_on_success(self):
        """
        proxy() повертає розпарсений JSON з відповіді сервісу
        при успішному HTTP 200
        """
        agg = _load_aggregator()
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json = MagicMock(return_value={"key": "value"})
        mock_client = AsyncMock()
        mock_client.request = AsyncMock(return_value=mock_resp)
        agg._http_client = mock_client
        try:
            assert await agg.proxy("GET", "http://svc/") == {"key": "value"}
        finally:
            agg._http_client = None

    @pytest.mark.asyncio
    async def test_proxy_raises_404_on_not_found(self):
        """
        HTTP 404 від внутрішнього сервісу транслюється
        у HTTPException з status_code=404
        Деталі помилки беруться з поля 'detail' у JSON відповіді
        """
        from fastapi import HTTPException
        agg = _load_aggregator()
        mock_resp = MagicMock()
        mock_resp.status_code = 404
        mock_resp.json = MagicMock(return_value={"detail": "not found"})
        mock_resp.text = "not found"
        mock_client = AsyncMock()
        mock_client.request = AsyncMock(return_value=mock_resp)
        agg._http_client = mock_client
        try:
            with pytest.raises(HTTPException) as exc:
                await agg.proxy("GET", "http://svc/")
            assert exc.value.status_code == 404
        finally:
            agg._http_client = None

    @pytest.mark.asyncio
    async def test_proxy_raises_503_on_connect_error(self):
        """
        httpx.ConnectError (сервіс недоступний) транслюється
        у HTTPException 503 Service Unavailable
        """
        import httpx
        from fastapi import HTTPException
        agg = _load_aggregator()
        mock_client = AsyncMock()
        mock_client.request = AsyncMock(side_effect=httpx.ConnectError("Connection refused"))
        agg._http_client = mock_client
        try:
            with pytest.raises(HTTPException) as exc:
                await agg.proxy("GET", "http://unreachable/")
            assert exc.value.status_code == 503
        finally:
            agg._http_client = None

    @pytest.mark.asyncio
    async def test_proxy_serializes_datetime(self):
        """
        Об'єкти datetime у тілі запиту коректно серіалізуються
        в ISO рядки перед відправкою
        """
        agg = _load_aggregator()
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json = MagicMock(return_value={"ok": True})
        mock_client = AsyncMock()
        mock_client.request = AsyncMock(return_value=mock_resp)
        agg._http_client = mock_client
        try:
            result = await agg.proxy("POST", "http://svc/", json={
                "dt": datetime(2026, 4, 14, 10, 0),
                "title": "Тест",
            })
        finally:
            agg._http_client = None
        assert result == {"ok": True}
        call_kwargs = mock_client.request.call_args[1]
        assert "content" in call_kwargs


# ─────────────────────────────────────────────────────────────────────────────
# Aggregator  JWT авторизація
# ─────────────────────────────────────────────────────────────────────────────

class TestAggregatorJwtAuth:
    
    def test_valid_token_returns_user_id(self):
        """
        Валідний access token повертає правильний user_id (поле 'sub')
        """
        import jwt as pyjwt
        from fastapi.security import HTTPAuthorizationCredentials
        agg = _load_aggregator()
        token = pyjwt.encode(
            {
                "sub": "user-99",
                "type": "access",
                "exp": datetime.now(tz=timezone.utc) + timedelta(hours=1)
            },
            "test-secret-key-that-is-long-enough-32b",
            algorithm="HS256"
        )
        creds = HTTPAuthorizationCredentials(scheme="Bearer", credentials=token)
        result = agg.get_current_user_id(creds)
        assert result == "user-99"

    def test_no_credentials_raises_401(self):
        """
        Відсутність токена (None замість credentials)
        повертає HTTP 401 Unauthorized
        """
        from fastapi import HTTPException
        agg = _load_aggregator()
        with pytest.raises(HTTPException) as exc:
            agg.get_current_user_id(None)  # немає токена
        assert exc.value.status_code == 401

    def test_refresh_token_as_access_raises_401(self):
        """
        refresh токен (type='refresh') відхиляється
        якщо передається там де очікується access токен
        """
        import jwt as pyjwt
        from fastapi import HTTPException
        from fastapi.security import HTTPAuthorizationCredentials
        agg = _load_aggregator()
        token = pyjwt.encode(
            {
                "sub": "u",
                "type": "refresh",  
                "exp": datetime.now(tz=timezone.utc) + timedelta(hours=1)
            },
            "test-secret-key-that-is-long-enough-32b",
            algorithm="HS256"
        )
        creds = HTTPAuthorizationCredentials(scheme="Bearer", credentials=token)
        with pytest.raises(HTTPException) as exc:
            agg.get_current_user_id(creds)
        assert exc.value.status_code == 401

    def test_expired_token_raises_401(self):
        """
        Прострочений токен (exp у минулому) відхиляється
        """
        import jwt as pyjwt
        from fastapi import HTTPException
        from fastapi.security import HTTPAuthorizationCredentials
        agg = _load_aggregator()
        token = pyjwt.encode(
            {
                "sub": "u",
                "type": "access",
                "exp": datetime.now(tz=timezone.utc) - timedelta(seconds=10)  # вже минув
            },
            "test-secret-key-that-is-long-enough-32b",
            algorithm="HS256"
        )
        creds = HTTPAuthorizationCredentials(scheme="Bearer", credentials=token)
        with pytest.raises(HTTPException) as exc:
            agg.get_current_user_id(creds)
        assert exc.value.status_code == 401
