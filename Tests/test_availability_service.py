"""
test_availability_service.py — тести для Availability Service.

Availability Service відповідає за:
  - валідацію типу ресурсу та часового діапазону
  - перевірку доступності ресурсу (check)
  - резервування ресурсу (reserve)
  - підтвердження резервування (confirm)
  - звільнення ресурсу (release)
  - рекомендацію вільного часу (recommend_time)

Стратегія тестування:
  - PostgreSQL замінено на AsyncMock — реальна БД не потрібна.
  - HTTP-запити до КПІ API та інших сервісів мокуються.
"""
import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from datetime import datetime, timezone, timedelta

from availability_service import (
    AvailabilityService,
    CheckRequest,
    ReserveRequest,
    ReleaseRequest,
    RecommendRequest,
)
from fastapi import HTTPException


def _dt(offset_hours=1):
    return datetime.now(tz=timezone.utc) + timedelta(hours=offset_hours)


def _make_conn_mock(fetchone=None, fetchall=None, rowcount=1):
    cur = AsyncMock()
    cur.execute = AsyncMock()
    cur.rowcount = rowcount
    cur.fetchone = AsyncMock(return_value=fetchone)
    cur.fetchall = AsyncMock(return_value=fetchall or [])

    conn = AsyncMock()
    conn.__aenter__ = AsyncMock(return_value=conn)
    conn.__aexit__ = AsyncMock(return_value=False)
    conn.cursor = MagicMock()
    conn.cursor.return_value.__aenter__ = AsyncMock(return_value=cur)
    conn.cursor.return_value.__aexit__ = AsyncMock(return_value=False)
    conn.commit = AsyncMock()
    return conn, cur


# ─────────────────────────────────────────────────────────────────────────────
# Валідація
# ─────────────────────────────────────────────────────────────────────────────

class TestAvailabilityServiceValidation:

    def test_validate_resource_type_invalid_raises(self):
        """Невідомий тип ресурсу відхиляється з HTTP 400"""
        svc = AvailabilityService()
        with pytest.raises(HTTPException) as exc:
            svc.validate_resource_type("UNKNOWN")
        assert exc.value.status_code == 400

    def test_validate_resource_type_valid(self):
        """Відомі типи ресурсів проходять валідацію"""
        svc = AvailabilityService()
        for rt in ("teacher", "student", "group"):
            svc.validate_resource_type(rt)  # не повинно кидати

    def test_validate_time_range_end_before_start_raises(self):
        """Кінець раніше початку відхиляється з HTTP 400"""
        svc = AvailabilityService()
        start = _dt(2)
        end = _dt(1)
        with pytest.raises(HTTPException) as exc:
            svc.validate_time_range(start, end)
        assert exc.value.status_code == 400

    def test_validate_time_range_same_time_raises(self):
        """Однаковий початок і кінець відхиляється"""
        svc = AvailabilityService()
        t = _dt(1)
        with pytest.raises(HTTPException) as exc:
            svc.validate_time_range(t, t)
        assert exc.value.status_code == 400

    def test_validate_time_range_ok(self):
        """Правильний діапазон проходить валідацію"""
        svc = AvailabilityService()
        svc.validate_time_range(_dt(1), _dt(3))  # не повинно кидати


# ─────────────────────────────────────────────────────────────────────────────
# Перевірка доступності
# ─────────────────────────────────────────────────────────────────────────────

class TestAvailabilityServiceCheck:

    @pytest.mark.asyncio
    async def test_check_invalid_resource_type_raises(self):
        """check() з невідомим типом ресурсу повертає HTTP 400"""
        svc = AvailabilityService()
        with pytest.raises(HTTPException) as exc:
            await svc.check(CheckRequest(
                resource_type="INVALID",
                resource_id="res-1",
                start_time=_dt(1),
                end_time=_dt(2),
            ))
        assert exc.value.status_code == 400

    @pytest.mark.asyncio
    async def test_check_available(self):
        """check() повертає is_available=True якщо ресурс вільний"""
        svc = AvailabilityService()
        conn, cur = _make_conn_mock(fetchone=None)  # немає записів — вільний
        with patch.object(svc, "connect", AsyncMock(return_value=conn)):
            result = await svc.check(CheckRequest(
                resource_type="teacher",
                resource_id="room-1",
                start_time=_dt(1),
                end_time=_dt(2),
            ))
        assert result.get("available") is True

    @pytest.mark.asyncio
    async def test_check_busy_slot_exists(self):
        """check() повертає is_available=False якщо є накладка"""
        svc = AvailabilityService()
        # fetchone повертає існуючий запис — ресурс зайнятий
        conn, cur = _make_conn_mock(fetchone=("reservation-id",))
        with patch.object(svc, "connect", AsyncMock(return_value=conn)):
            result = await svc.check(CheckRequest(
                resource_type="teacher",
                resource_id="room-1",
                start_time=_dt(1),
                end_time=_dt(2),
            ))
        assert result.get("available") is False


# ─────────────────────────────────────────────────────────────────────────────
# Резервування
# ─────────────────────────────────────────────────────────────────────────────

class TestAvailabilityServiceReserve:

    @pytest.mark.asyncio
    async def test_reserve_invalid_resource_type_raises(self):
        """reserve() з невідомим типом ресурсу повертає HTTP 400"""
        svc = AvailabilityService()
        with pytest.raises(HTTPException) as exc:
            await svc.reserve(ReserveRequest(
                request_id="req-1",
                resource_type="INVALID",
                resource_id="res-1",
                start_time=_dt(1),
                end_time=_dt(2),
                purpose="test",
            ))
        assert exc.value.status_code == 400

    @pytest.mark.asyncio
    async def test_reserve_invalid_time_range_raises(self):
        """reserve() з кінцем раніше початку повертає HTTP 400"""
        svc = AvailabilityService()
        with pytest.raises(HTTPException) as exc:
            await svc.reserve(ReserveRequest(
                request_id="req-1",
                resource_type="teacher",
                resource_id="res-1",
                start_time=_dt(3),
                end_time=_dt(1),
                purpose="test",
            ))
        assert exc.value.status_code == 400

    @pytest.mark.asyncio
    async def test_reserve_success_returns_request_id(self):
        """reserve() повертає request_id при успіху"""
        svc = AvailabilityService()
        conn, cur = _make_conn_mock(fetchone=None)  # ресурс вільний
        with patch.object(svc, "connect", AsyncMock(return_value=conn)):
            result = await svc.reserve(ReserveRequest(
                request_id="req-1",
                resource_type="teacher",
                resource_id="res-1",
                start_time=_dt(1),
                end_time=_dt(2),
                purpose="test",
            ))
        assert "reservation_id" in result or "request_id" in result

    @pytest.mark.asyncio
    async def test_reserve_executes_insert(self):
        """reserve() виконує INSERT INTO busy_slots"""
        svc = AvailabilityService()
        conn, cur = _make_conn_mock(fetchone=None)
        with patch.object(svc, "connect", AsyncMock(return_value=conn)):
            await svc.reserve(ReserveRequest(
                request_id="req-1",
                resource_type="teacher",
                resource_id="res-1",
                start_time=_dt(1),
                end_time=_dt(2),
                purpose="test",
            ))
        calls = [str(c) for c in cur.execute.call_args_list]
        assert any("INSERT" in c for c in calls)


# ─────────────────────────────────────────────────────────────────────────────
# Звільнення ресурсу
# ─────────────────────────────────────────────────────────────────────────────

class TestAvailabilityServiceRelease:

    @pytest.mark.asyncio
    async def test_release_nothing_found_raises_404(self):
        """release() повертає HTTP 404 якщо запис не знайдено"""
        svc = AvailabilityService()
        conn, cur = _make_conn_mock(rowcount=0)
        with patch.object(svc, "connect", AsyncMock(return_value=conn)):
            with pytest.raises(HTTPException) as exc:
                await svc.release(ReleaseRequest(
                    source="consultation",
                    source_ref="req-1",
                ))
            assert exc.value.status_code == 404

    @pytest.mark.asyncio
    async def test_release_success(self):
        """release() повертає status='released' при успіху"""
        svc = AvailabilityService()
        conn, cur = _make_conn_mock(rowcount=1)
        with patch.object(svc, "connect", AsyncMock(return_value=conn)):
            result = await svc.release(ReleaseRequest(
                source="consultation",
                source_ref="req-1",
            ))
        assert result.get("released") is True

    @pytest.mark.asyncio
    async def test_release_executes_update(self):
        """release() виконує UPDATE або DELETE для busy_slots"""
        svc = AvailabilityService()
        conn, cur = _make_conn_mock(rowcount=1)
        with patch.object(svc, "connect", AsyncMock(return_value=conn)):
            await svc.release(ReleaseRequest(
                source="consultation",
                source_ref="req-1",
            ))
        calls = [str(c) for c in cur.execute.call_args_list]
        assert any("UPDATE" in c or "DELETE" in c for c in calls)
