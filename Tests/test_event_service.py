"""
Event Service відповідає за управління подіями кафедри:
  - створення подій різних типів (MEETING, EXAM, ANNOUNCEMENT тощо)
  - запрошення учасників (за user_id, групою або кафедрою)
  - RSVP — підтвердження або відхилення участі
  - редагування та видалення подій (тільки автором)
  - отримання списку подій для користувача
  - список pending-запрошень

Стратегія тестування:
  - PostgreSQL замінено на AsyncMock.
  - HTTP-запити до Identity Service (для розгортання груп в user_id) мокуються.
  - asyncio.create_task (для відправки нотифікацій) мокується щоб уникнути
    RuntimeWarning про незавершені корутини.
"""
import pytest
import sys
import os

from unittest.mock import AsyncMock, MagicMock, patch
from datetime import datetime, timezone, timedelta

import event_service as es
from event_service import (
    EventService,
    CreateEventRequest,
    UpdateEventRequest,
    RsvpRequest,
    InviteTarget,
)
from fastapi import HTTPException


def _start_end(offset_hours=24, duration_hours=2):
    """
    Повертає (start, end) у майбутньому для тестових подій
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
# Створення подій
# ─────────────────────────────────────────────────────────────────────────────

class TestEventServiceCreate:

    def _make_request(self, **kwargs):
        """
        Допоміжний метод для створення тестового запиту на подію
        """
        start, end = _start_end()
        defaults = dict(
            title="Тестова подія",
            event_type="MEETING",
            start_time=start,
            end_time=end,
            created_by="user-1",
        )
        defaults.update(kwargs)
        return CreateEventRequest(**defaults)

    @pytest.mark.asyncio
    async def test_create_invalid_type_raises(self):
        """
        Подія з невідомим event_type відхиляється з HTTP 400
        Допустимі типи: MEETING, EXAM, ANNOUNCEMENT, PERSONAL,
        GUEST_LECTURE, MASTERCLASS, SEMINAR
        """
        svc = EventService()
        with pytest.raises(HTTPException) as exc:
            await svc.create_event(self._make_request(event_type="UNKNOWN_TYPE"))
        assert exc.value.status_code == 400

    @pytest.mark.asyncio
    async def test_create_event_success_returns_event_id(self):
        """
        Успішне створення події повертає поле event_id 
        """
        svc = EventService()
        conn, cur = _make_conn_mock()
        with patch.object(svc, "connect", AsyncMock(return_value=conn)):
            with patch.object(svc, "resolve_invitees", AsyncMock(return_value=set())):
                result = await svc.create_event(self._make_request())
        assert "event_id" in result
        assert len(result["event_id"]) == 36  

    @pytest.mark.asyncio
    async def test_create_event_inserts_author_as_accepted(self):
        """
        Автор події автоматично додається в event_invitations
        зі статусом ACCEPTED (і не отримує запрошення)
        """
        svc = EventService()
        conn, cur = _make_conn_mock()
        with patch.object(svc, "connect", AsyncMock(return_value=conn)):
            with patch.object(svc, "resolve_invitees", AsyncMock(return_value=set())):
                await svc.create_event(self._make_request())
        calls = [str(c) for c in cur.execute.call_args_list]
        assert any("INSERT INTO events" in c for c in calls)
        assert any("ACCEPTED" in c for c in calls)  # автор одразу ACCEPTED

    @pytest.mark.asyncio
    async def test_create_event_with_invitees(self):
        """
        Кількість запрошених у відповіді відповідає
        кількості user_id повернутих resolve_invitees()
        """
        svc = EventService()
        conn, cur = _make_conn_mock()
        invitees = {"user-2", "user-3"}
        with patch.object(svc, "connect", AsyncMock(return_value=conn)):
            with patch.object(svc, "resolve_invitees", AsyncMock(return_value=invitees)):
                with patch("event_service.asyncio.create_task"):  # мок нотифікацій
                    result = await svc.create_event(self._make_request())
        assert result["invited_count"] == len(invitees)

    @pytest.mark.asyncio
    async def test_create_valid_event_types(self):
        """
        Всі підтримувані типи подій проходять валідацію
        """
        import event_service as es_mod

        def _noop_task(coro):
            if hasattr(coro, 'close'):
                coro.close()

        svc = EventService()
        for etype in ("MEETING", "EXAM", "ANNOUNCEMENT", "PERSONAL", "GUEST_LECTURE"):
            conn, cur = _make_conn_mock()
            orig_push = es_mod.push_notification
            orig_sync = es_mod.sync_to_google
            es_mod.push_notification = AsyncMock()
            es_mod.sync_to_google    = AsyncMock()
            try:
                with patch.object(svc, "connect", AsyncMock(return_value=conn)):
                    with patch.object(svc, "resolve_invitees", AsyncMock(return_value=set())):
                        with patch("event_service.asyncio.create_task", _noop_task):
                            result = await svc.create_event(self._make_request(event_type=etype))
            finally:
                es_mod.push_notification = orig_push
                es_mod.sync_to_google    = orig_sync
            assert "event_id" in result


# ─────────────────────────────────────────────────────────────────────────────
# Підтвердження участі
# ─────────────────────────────────────────────────────────────────────────────

class TestEventServiceRsvp:

    @pytest.mark.asyncio
    async def test_rsvp_invalid_status_raises(self):
        """
        Підтвердження участі з неприпустимим статусом відхиляється з HTTP 400
        Допустимі значення: тільки 'ACCEPTED' або 'DECLINED'
        """
        svc = EventService()
        with pytest.raises(HTTPException) as exc:
            await svc.rsvp("event-1", RsvpRequest(user_id="user-1", status="MAYBE"))
        assert exc.value.status_code == 400

    @pytest.mark.asyncio
    async def test_rsvp_not_found_raises(self):
        """
        Підтвердження участі повертає HTTP 404 якщо запрошення для цього
        користувача і події не знайдено (або вже відповів)
        """
        svc = EventService()
        cur = AsyncMock()
        cur.execute = AsyncMock()
        cur.rowcount = 0  # запрошення не знайдено

        conn = AsyncMock()
        conn.__aenter__ = AsyncMock(return_value=conn)
        conn.__aexit__ = AsyncMock(return_value=False)
        conn.cursor = MagicMock()
        conn.cursor.return_value.__aenter__ = AsyncMock(return_value=cur)
        conn.cursor.return_value.__aexit__ = AsyncMock(return_value=False)
        conn.commit = AsyncMock()

        with patch.object(svc, "connect", AsyncMock(return_value=conn)):
            with pytest.raises(HTTPException) as exc:
                await svc.rsvp("event-1", RsvpRequest(user_id="user-1", status="ACCEPTED"))
            assert exc.value.status_code == 404

    @pytest.mark.asyncio
    async def test_rsvp_success(self):
        """
        Успішне підтвердження повертає event_id і оновлений статус.
        """
        svc = EventService()
        conn, cur = _make_conn_mock(rowcount=1)
        with patch.object(svc, "connect", AsyncMock(return_value=conn)):
            result = await svc.rsvp("event-1", RsvpRequest(user_id="user-1", status="ACCEPTED"))
        assert result["status"] == "ACCEPTED"
        assert result["event_id"] == "event-1"


# ─────────────────────────────────────────────────────────────────────────────
# Редагування та видалення подій
# ─────────────────────────────────────────────────────────────────────────────

class TestEventServiceUpdateDelete:

    @pytest.mark.asyncio
    async def test_update_event_not_found_raises(self):
        """
        Оновлення неіснуючої події повертає HTTP 404
        """
        svc = EventService()
        conn, cur = _make_conn_mock(fetchone=None)
        with patch.object(svc, "connect", AsyncMock(return_value=conn)):
            with pytest.raises(HTTPException) as exc:
                await svc.update_event("event-1", "user-1", UpdateEventRequest(title="New"))
            assert exc.value.status_code == 404

    @pytest.mark.asyncio
    async def test_update_event_not_author_raises(self):
        """
        Оновлення події не автором повертає HTTP 403
        """
        svc = EventService()
        conn, cur = _make_conn_mock(fetchone=("other-user",))  
        with patch.object(svc, "connect", AsyncMock(return_value=conn)):
            with pytest.raises(HTTPException) as exc:
                await svc.update_event("event-1", "user-1", UpdateEventRequest(title="New"))
            assert exc.value.status_code == 403

    @pytest.mark.asyncio
    async def test_update_event_success(self):
        """
        Успішне оновлення повертає status='updated' і event_id
        """
        svc = EventService()
        conn, cur = _make_conn_mock(fetchone=("user-1",))  # created_by == user_id
        with patch.object(svc, "connect", AsyncMock(return_value=conn)):
            result = await svc.update_event("event-1", "user-1", UpdateEventRequest(title="Updated"))
        assert result["status"] == "updated"

    @pytest.mark.asyncio
    async def test_delete_event_not_found_raises(self):
        """
        Видалення неіснуючої події повертає HTTP 404
        """
        svc = EventService()
        conn, cur = _make_conn_mock(fetchone=None)
        with patch.object(svc, "connect", AsyncMock(return_value=conn)):
            with pytest.raises(HTTPException) as exc:
                await svc.delete_event("event-1", "user-1")
            assert exc.value.status_code == 404

    @pytest.mark.asyncio
    async def test_delete_event_not_author_raises(self):
        """
        Видалення події не автором повертає HTTP 403
        """
        svc = EventService()
        conn, cur = _make_conn_mock(fetchone=("other-user",))
        with patch.object(svc, "connect", AsyncMock(return_value=conn)):
            with pytest.raises(HTTPException) as exc:
                await svc.delete_event("event-1", "user-1")
            assert exc.value.status_code == 403

    @pytest.mark.asyncio
    async def test_delete_event_success(self):
        """
        Успішне видалення повертає status='deleted' і event_id
        """
        svc = EventService()
        conn, cur = _make_conn_mock(fetchone=("user-1",))
        with patch.object(svc, "connect", AsyncMock(return_value=conn)):
            result = await svc.delete_event("event-1", "user-1")
        assert result["status"] == "deleted"


# ─────────────────────────────────────────────────────────────────────────────
# Отримання списку подій
# ─────────────────────────────────────────────────────────────────────────────

class TestEventServiceGetEvents:

    @pytest.mark.asyncio
    async def test_get_events_returns_list(self):
        """
        get_events_for_user() повертає список подій у правильному форматі
        """
        svc = EventService()
        now = datetime.now(tz=timezone.utc)
        later = now + timedelta(hours=2)
        fake_rows = [
            ("ev-1", "Подія", "Опис", "MEETING",
             now, later, "offline", None,
             "user-1", now, "ACCEPTED"),
        ]
        conn, cur = _make_conn_mock(fetchall=fake_rows)
        with patch.object(svc, "connect", AsyncMock(return_value=conn)):
            result = await svc.get_events_for_user("user-1")
        assert len(result) == 1
        assert result[0]["event_id"] == "ev-1"
        assert result[0]["rsvp_status"] == "ACCEPTED"

    @pytest.mark.asyncio
    async def test_get_pending_invitations(self):
        """
        get_pending_invitations() повертає список непідтверджених
        запрошень для користувача
        """
        svc = EventService()
        now = datetime.now(tz=timezone.utc)
        fake_rows = [
            ("ev-2", "Запрошення", "MEETING", now, "Кімната 302", "inv-1"),
        ]
        conn, cur = _make_conn_mock(fetchall=fake_rows)
        with patch.object(svc, "connect", AsyncMock(return_value=conn)):
            result = await svc.get_pending_invitations("user-1")
        assert len(result) == 1
        assert result[0]["invitation_id"] == "inv-1"
