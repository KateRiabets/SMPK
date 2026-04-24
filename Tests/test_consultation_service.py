"""
Consultation Service реалізує повний цикл консультацій:
  1. Викладач створює слот (вільний час для консультацій)
  2. Студент подає заявку на слот
  3. Система перевіряє конфлікт з розкладом КПІ
  4. Якщо конфлікту немає (або студент підтвердив) — заявка зберігається
  5. Availability Service резервує час викладача
  6. Викладач підтверджує (APPROVE) або відхиляє (REJECT) заявку
  7. При підтвердженні — створюється консультація і busy_slot
  8. Будь-хто може скасувати через cancel_request / cancel_consultation

Стратегія тестування:
  - PostgreSQL замінено на AsyncMock.
  - HTTP-запити до Identity Service і Availability Service мокуються.
  - Перевіряється бізнес-логіка кожного кроку і коректні HTTP-коди помилок.
"""
import pytest
import sys
import os

from unittest.mock import AsyncMock, MagicMock, patch
from datetime import datetime, timezone, timedelta

import consultation_service as cs
from consultation_service import (
    ConsultationService,
    CreateSlotRequest,
    CreateRequestRequest,
    ReviewRequestRequest,
    CancelRequestRequest,
    CancelConsultationRequest,
)
from fastapi import HTTPException

IDENTITY_URL = "http://identity:8000"
AVAILABILITY_URL = "http://availability:8002"


def _make_svc():
    """
    Повертає новий екземпляр ConsultationService з тестовими URL
    """
    return ConsultationService(IDENTITY_URL, AVAILABILITY_URL)


def _start_end(offset_hours=24, duration_hours=1):
    """
    Повертає (start, end) у майбутньому для тестових слотів
    """
    start = datetime.now(tz=timezone.utc) + timedelta(hours=offset_hours)
    end = start + timedelta(hours=duration_hours)
    return start, end


def _make_conn_mock(fetchone=None, fetchall=None, rowcount=1):
    """
    Будує mock підключення до БД
    """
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
# Створення слотів
# ─────────────────────────────────────────────────────────────────────────────

class TestCreateSlot:

    @pytest.mark.asyncio
    async def test_create_slot_end_before_start_raises(self):
        """
        Перевіряє що слот де end <= start відхиляється з HTTP 400
        Захист від некоректних часових проміжків
        """
        svc = _make_svc()
        start, end = _start_end()
        with patch.object(svc, "check_user_role", AsyncMock()):
            with pytest.raises(HTTPException) as exc:
                await svc.create_slot(CreateSlotRequest(
                    teacher_user_id="t-1",
                    start_time=end, end_time=start,  # навмисно переставлені
                    format="offline"
                ))
            assert exc.value.status_code == 400

    @pytest.mark.asyncio
    async def test_create_slot_too_short_raises(self):
        """
        Мінімальна тривалість консультації  15 хвилин
        """
        svc = _make_svc()
        start = datetime.now(tz=timezone.utc) + timedelta(hours=1)
        end = start + timedelta(minutes=10)  # лише 10 хвилин — замало
        with patch.object(svc, "check_user_role", AsyncMock()):
            with pytest.raises(HTTPException) as exc:
                await svc.create_slot(CreateSlotRequest(
                    teacher_user_id="t-1",
                    start_time=start, end_time=end,
                    format="offline"
                ))
            assert exc.value.status_code == 400

    @pytest.mark.asyncio
    async def test_create_slot_overlap_raises(self):
        """
        Слот що перекривається з існуючим слотом викладача
        відхиляється з HTTP 409 Conflict
        """
        svc = _make_svc()
        start, end = _start_end()
        conn, cur = _make_conn_mock(fetchone=("existing-slot",))  # є перекриття
        with patch.object(svc, "check_user_role", AsyncMock()):
            with patch.object(svc, "connect", AsyncMock(return_value=conn)):
                with pytest.raises(HTTPException) as exc:
                    await svc.create_slot(CreateSlotRequest(
                        teacher_user_id="t-1",
                        start_time=start, end_time=end,
                        format="offline"
                    ))
                assert exc.value.status_code == 409

    @pytest.mark.asyncio
    async def test_create_slot_success(self):
        """
        Створення і повернення коректноого слоту slot_id
        """
        svc = _make_svc()
        start, end = _start_end()
        conn, cur = _make_conn_mock(fetchone=None)  # перекриттів немає
        with patch.object(svc, "check_user_role", AsyncMock()):
            with patch.object(svc, "connect", AsyncMock(return_value=conn)):
                result = await svc.create_slot(CreateSlotRequest(
                    teacher_user_id="t-1",
                    start_time=start, end_time=end,
                    format="offline"
                ))
        assert "slot_id" in result


# ─────────────────────────────────────────────────────────────────────────────
# Видалення слотів
# ─────────────────────────────────────────────────────────────────────────────

class TestDeleteSlot:

    @pytest.mark.asyncio
    async def test_delete_slot_not_found_raises(self):
        """
        Видалення неіснуючого слоту повертає HTTP 404
        """
        svc = _make_svc()
        conn, cur = _make_conn_mock(fetchone=None)
        with patch.object(svc, "connect", AsyncMock(return_value=conn)):
            with pytest.raises(HTTPException) as exc:
                await svc.delete_slot("nonexistent-slot")
            assert exc.value.status_code == 404

    @pytest.mark.asyncio
    async def test_delete_slot_with_active_requests_raises(self):
        """
        Слот з активними заявками  не можна видалити
        """
        svc = _make_svc()
        cur = AsyncMock()
        cur.execute = AsyncMock()
        cur.fetchone = AsyncMock(side_effect=[("slot-id",), (1,)])
        conn = AsyncMock()
        conn.__aenter__ = AsyncMock(return_value=conn)
        conn.__aexit__ = AsyncMock(return_value=False)
        conn.cursor = MagicMock()
        conn.cursor.return_value.__aenter__ = AsyncMock(return_value=cur)
        conn.cursor.return_value.__aexit__ = AsyncMock(return_value=False)
        conn.commit = AsyncMock()

        with patch.object(svc, "connect", AsyncMock(return_value=conn)):
            with pytest.raises(HTTPException) as exc:
                await svc.delete_slot("slot-with-requests")
            assert exc.value.status_code == 409

    @pytest.mark.asyncio
    async def test_delete_slot_success(self):
        """
        Слот без активних заявок успішно видаляється
        """
        svc = _make_svc()
        cur = AsyncMock()
        cur.execute = AsyncMock()
        # Слот знайдено, але активних заявок немає
        cur.fetchone = AsyncMock(side_effect=[("slot-id",), None])

        conn = AsyncMock()
        conn.__aenter__ = AsyncMock(return_value=conn)
        conn.__aexit__ = AsyncMock(return_value=False)
        conn.cursor = MagicMock()
        conn.cursor.return_value.__aenter__ = AsyncMock(return_value=cur)
        conn.cursor.return_value.__aexit__ = AsyncMock(return_value=False)
        conn.commit = AsyncMock()

        with patch.object(svc, "connect", AsyncMock(return_value=conn)):
            result = await svc.delete_slot("slot-1")
        assert result["status"] == "deleted"


# ─────────────────────────────────────────────────────────────────────────────
# Створення заявок на консультацію
# ─────────────────────────────────────────────────────────────────────────────

class TestCreateRequest:
    
    def _make_request_data(self, **kwargs):
        """
        Створює тестові дані заявки з дефолтними значеннями
        """
        defaults = dict(
            student_user_id="student-1",
            slot_id="slot-1",
            topic="Питання по лабі",
        )
        defaults.update(kwargs)
        return CreateRequestRequest(**defaults)

    @pytest.mark.asyncio
    async def test_create_request_slot_not_found_raises(self):
        """
        Заявка на неіснуючий слот повертає HTTP 404
        """
        svc = _make_svc()
        conn, cur = _make_conn_mock(fetchone=None)
        with patch.object(svc, "check_user_role", AsyncMock()):
            with patch.object(svc, "connect", AsyncMock(return_value=conn)):
                with pytest.raises(HTTPException) as exc:
                    await svc.create_request(self._make_request_data())
                assert exc.value.status_code == 404

    @pytest.mark.asyncio
    async def test_create_request_slot_not_available_raises(self):
        """
        Слот вже зайнятий іншою заявкою
        """
        svc = _make_svc()
        start, end = _start_end()
        # is_available=False означає слот вже зайнятий
        slot_row = ("slot-1", False, "teacher-1", start, end)
        conn, cur = _make_conn_mock(fetchone=slot_row)
        with patch.object(svc, "check_user_role", AsyncMock()):
            with patch.object(svc, "connect", AsyncMock(return_value=conn)):
                with pytest.raises(HTTPException) as exc:
                    await svc.create_request(self._make_request_data())
                assert exc.value.status_code == 409

    @pytest.mark.asyncio
    async def test_create_request_schedule_conflict_without_force_raises(self):
        """
        Конфлікт з розкладом КПІ (студент має пару в цей час)
        повертає HTTP 409 з деталями конфлікту
        """
        svc = _make_svc()
        start, end = _start_end()
        slot_row = ("slot-1", True, "teacher-1", start, end)
        conn, cur = _make_conn_mock(fetchone=slot_row)

        with patch.object(svc, "check_user_role", AsyncMock()):
            with patch.object(svc, "connect", AsyncMock(return_value=conn)):
                with patch.object(svc, "check_student_schedule_conflict",
                                   AsyncMock(return_value={
                                       "has_conflict": True,
                                       "reason": "Алгоритми о 10:25"  # назва пари і час
                                   })):
                    with pytest.raises(HTTPException) as exc:
                        await svc.create_request(self._make_request_data(force=False))
                    assert exc.value.status_code == 409

    @pytest.mark.asyncio
    async def test_create_request_with_force_ignores_conflict(self):
        """
        force=True дозволяє подати заявку попри конфлікт з розкладом
        """
        svc = _make_svc()
        start, end = _start_end()
        slot_row = ("slot-1", True, "teacher-1", start, end)
        conn, cur = _make_conn_mock(fetchone=slot_row)

        with patch.object(svc, "check_user_role", AsyncMock()):
            with patch.object(svc, "connect", AsyncMock(return_value=conn)):
                with patch.object(svc, "check_student_schedule_conflict",
                                   AsyncMock(return_value={"has_conflict": True, "reason": "Пара"})):
                    with patch.object(svc, "availability_reserve", AsyncMock()):
                        with patch.object(svc, "_notify", AsyncMock()):
                            result = await svc.create_request(
                                self._make_request_data(force=True)  # ігноруємо конфлікт
                            )
        assert "request_id" in result
        assert result["status"] == "PENDING"


# ─────────────────────────────────────────────────────────────────────────────
# Розгляд заявок викладачем
# ─────────────────────────────────────────────────────────────────────────────

class TestReviewRequest:
    @pytest.mark.asyncio
    async def test_review_invalid_action_raises(self):
        """
        Дія відмінна від APPROVE/REJECT відхиляється з HTTP 400
        """
        svc = _make_svc()
        with patch.object(svc, "check_user_role", AsyncMock()):
            with pytest.raises(HTTPException) as exc:
                await svc.review_request(ReviewRequestRequest(
                    request_id="req-1", teacher_user_id="t-1",
                    action="IGNORE"  # неприпустима дія
                ))
            assert exc.value.status_code == 400

    @pytest.mark.asyncio
    async def test_review_request_not_found_raises(self):
        """
        Розгляд неіснуючої заявки (або чужої заявки) повертає HTTP 404
        """
        svc = _make_svc()
        conn, cur = _make_conn_mock(fetchone=None)
        with patch.object(svc, "check_user_role", AsyncMock()):
            with patch.object(svc, "connect", AsyncMock(return_value=conn)):
                with pytest.raises(HTTPException) as exc:
                    await svc.review_request(ReviewRequestRequest(
                        request_id="req-1", teacher_user_id="t-1", action="APPROVE"
                    ))
                assert exc.value.status_code == 404

    @pytest.mark.asyncio
    async def test_review_already_processed_raises(self):
        """
        Заявку зі статусом APPROVED не можна повторно підтвердити або відхилити
        """
        svc = _make_svc()
        req_row = ("req-1", "APPROVED", "slot-1", "student-1")
        conn, cur = _make_conn_mock(fetchone=req_row)
        with patch.object(svc, "check_user_role", AsyncMock()):
            with patch.object(svc, "connect", AsyncMock(return_value=conn)):
                with pytest.raises(HTTPException) as exc:
                    await svc.review_request(ReviewRequestRequest(
                        request_id="req-1", teacher_user_id="t-1", action="APPROVE"
                    ))
                assert exc.value.status_code == 409


# ─────────────────────────────────────────────────────────────────────────────
# Скасування заявок студентом
# ─────────────────────────────────────────────────────────────────────────────

class TestCancelRequest:

    @pytest.mark.asyncio
    async def test_cancel_request_not_found_raises(self):
        """
        Скасування чужої або неіснуючої заявки повертає HTTP 404
        """
        svc = _make_svc()
        conn, cur = _make_conn_mock(fetchone=None)
        with patch.object(svc, "check_user_role", AsyncMock()):
            with patch.object(svc, "connect", AsyncMock(return_value=conn)):
                with pytest.raises(HTTPException) as exc:
                    await svc.cancel_request(CancelRequestRequest(
                        request_id="req-1", student_user_id="s-1"
                    ))
                assert exc.value.status_code == 404

    @pytest.mark.asyncio
    async def test_cancel_request_not_pending_raises(self):
        """
        Заявку зі статусом не PENDING (наприклад APPROVED) не можна скасувати
        """
        svc = _make_svc()
        req_row = ("req-1", "APPROVED", "slot-1")  # статус APPROVED, не PENDING
        conn, cur = _make_conn_mock(fetchone=req_row)
        with patch.object(svc, "check_user_role", AsyncMock()):
            with patch.object(svc, "connect", AsyncMock(return_value=conn)):
                with pytest.raises(HTTPException) as exc:
                    await svc.cancel_request(CancelRequestRequest(
                        request_id="req-1", student_user_id="s-1"
                    ))
                assert exc.value.status_code == 409

    @pytest.mark.asyncio
    async def test_cancel_request_success(self):
        """
        Успішне скасування PENDING заявки повертає status='CANCELLED'
        """
        svc = _make_svc()
        req_row = ("req-1", "PENDING", "slot-1")
        conn, cur = _make_conn_mock(fetchone=req_row)
        with patch.object(svc, "check_user_role", AsyncMock()):
            with patch.object(svc, "connect", AsyncMock(return_value=conn)):
                with patch.object(svc, "availability_release", AsyncMock()):
                    result = await svc.cancel_request(CancelRequestRequest(
                        request_id="req-1", student_user_id="s-1"
                    ))
        assert result["status"] == "CANCELLED"


# ─────────────────────────────────────────────────────────────────────────────
# Скасування підтвердженої консультації
# ─────────────────────────────────────────────────────────────────────────────

class TestCancelConsultation:

    @pytest.mark.asyncio
    async def test_cancel_consultation_not_found_raises(self):
        """
        Скасування неіснуючої консультації повертає HTTP 404
        """
        svc = _make_svc()
        conn, cur = _make_conn_mock(fetchone=None)
        with patch.object(svc, "connect", AsyncMock(return_value=conn)):
            with pytest.raises(HTTPException) as exc:
                await svc.cancel_consultation(CancelConsultationRequest(
                    consultation_id="cons-1", user_id="user-1"
                ))
            assert exc.value.status_code == 404

    @pytest.mark.asyncio
    async def test_cancel_consultation_wrong_user_raises(self):
        """
        Тільки учасники консультації мають право її скасувати
        """
        svc = _make_svc()
        # Рядок: (id, status, request_id, student_id, teacher_id, slot_id)
        row = ("cons-1", "SCHEDULED", "req-1", "student-1", "teacher-1", "slot-1")
        conn, cur = _make_conn_mock(fetchone=row)
        with patch.object(svc, "connect", AsyncMock(return_value=conn)):
            with pytest.raises(HTTPException) as exc:
                await svc.cancel_consultation(CancelConsultationRequest(
                    consultation_id="cons-1",
                    user_id="stranger-user"  # не студент і не викладач
                ))
            assert exc.value.status_code == 403

    @pytest.mark.asyncio
    async def test_cancel_consultation_not_scheduled_raises(self):
        """
        Скасовану консультацію не можна скасувати повторно
        """
        svc = _make_svc()
        row = ("cons-1", "CANCELLED", "req-1", "student-1", "teacher-1", "slot-1")
        conn, cur = _make_conn_mock(fetchone=row)
        with patch.object(svc, "connect", AsyncMock(return_value=conn)):
            with pytest.raises(HTTPException) as exc:
                await svc.cancel_consultation(CancelConsultationRequest(
                    consultation_id="cons-1", user_id="student-1"
                ))
            assert exc.value.status_code == 409

    @pytest.mark.asyncio
    async def test_cancel_consultation_success(self):
        """
        Учасник може успішно скасувати SCHEDULED консультацію
        """
        svc = _make_svc()
        row = ("cons-1", "SCHEDULED", "req-1", "student-1", "teacher-1", "slot-1")
        conn, cur = _make_conn_mock(fetchone=row)
        with patch.object(svc, "connect", AsyncMock(return_value=conn)):
            with patch.object(svc, "availability_release", AsyncMock()):
                result = await svc.cancel_consultation(CancelConsultationRequest(
                    consultation_id="cons-1", user_id="student-1"
                ))
        assert result["status"] == "CANCELLED"


# ─────────────────────────────────────────────────────────────────────────────
# Отримання консультації
# ─────────────────────────────────────────────────────────────────────────────

class TestGetConsultation:

    @pytest.mark.asyncio
    async def test_get_consultation_not_found_raises(self):
        """
        Запит неіснуючої консультації повертає HTTP 404
        """
        svc = _make_svc()
        conn, cur = _make_conn_mock(fetchone=None)
        with patch.object(svc, "connect", AsyncMock(return_value=conn)):
            with pytest.raises(HTTPException) as exc:
                await svc.get_consultation("nonexistent-id")
            assert exc.value.status_code == 404

    @pytest.mark.asyncio
    async def test_get_consultation_returns_dict(self):
        """
        get_consultation() повертає dict з усіма потрібними полями:
        consultation_id, status, topic та ін
        """
        svc = _make_svc()
        now = datetime.now(tz=timezone.utc)
        # Рядок: (id, date_time, duration_minutes, status, student_id, teacher_id, topic, comment)
        row = ("cons-1", now, 60, "SCHEDULED", "student-1", "teacher-1", "Тема", "Коментар")
        conn, cur = _make_conn_mock(fetchone=row)
        with patch.object(svc, "connect", AsyncMock(return_value=conn)):
            result = await svc.get_consultation("cons-1")
        assert result["consultation_id"] == "cons-1"
        assert result["status"] == "SCHEDULED"
        assert result["topic"] == "Тема"


# ─────────────────────────────────────────────────────────────────────────────
# Перевірка ролі користувача через Identity Service
# ─────────────────────────────────────────────────────────────────────────────

class TestCheckUserRole:

    @pytest.mark.asyncio
    async def test_check_role_user_not_found_raises(self):
        """
        HTTP 404 від Identity Service (користувач не знайдений)=
        = у HTTP 404 від Consultation Service
        """
        svc = _make_svc()
        mock_resp = MagicMock()
        mock_resp.status_code = 404  # Identity Service: користувач не знайдений
        with patch("consultation_service.httpx.AsyncClient") as mock_client:
            mock_client.return_value.__aenter__ = AsyncMock(return_value=mock_client.return_value)
            mock_client.return_value.__aexit__ = AsyncMock(return_value=False)
            mock_client.return_value.get = AsyncMock(return_value=mock_resp)
            with pytest.raises(HTTPException) as exc:
                await svc.check_user_role("user-1", "STU")
            assert exc.value.status_code == 404

    @pytest.mark.asyncio
    async def test_check_role_wrong_role_raises(self):
        """
        Якщо Identity Service підтвердив
        що користувач існує, але має іншу роль ніж очікується повертається HTTP 403
        """
        svc = _make_svc()
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json = MagicMock(return_value={"roles": ["TEA"]})  
        with patch("consultation_service.httpx.AsyncClient") as mock_client:
            mock_client.return_value.__aenter__ = AsyncMock(return_value=mock_client.return_value)
            mock_client.return_value.__aexit__ = AsyncMock(return_value=False)
            mock_client.return_value.get = AsyncMock(return_value=mock_resp)
            with pytest.raises(HTTPException) as exc:
                await svc.check_user_role("user-1", "STU")  # очікуємо STU
            assert exc.value.status_code == 403
