"""
test_notification_service.py — тести для Notification Service (notification_service.py).

Notification Service відповідає за:
  - створення нових сповіщень (consultation_request, consultation_approved,
    consultation_rejected, event_invite)
  - отримання непрочитаних сповіщень для конкретного користувача
  - позначення сповіщень як прочитаних (одне або всі одразу)
  - підрахунок непрочитаних сповіщень (для значка у UI)

Стратегія тестування:
  - PostgreSQL замінено на AsyncMock — реальна БД не потрібна.
  - Перевіряється правильність SQL-запитів (через call_args) і
    структура відповідей (поля, типи, значення).
"""
import pytest
import sys
import os

from unittest.mock import AsyncMock, MagicMock, patch
from datetime import datetime, timezone

import notification_service as ns
from notification_service import (
    NotificationService,
    CreateNotificationRequest,
)


def _make_conn_mock(fetchone=None, fetchall=None):
    """
    Будує mock підключення до БД
    """
    cur = AsyncMock()
    cur.execute = AsyncMock()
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


class TestNotificationService:

    def make_data(self, **kwargs):

        defaults = dict(
            user_id="user-1",
            type="consultation_request",
            title="Тест",
            body="Тіло повідомлення",
            link_type="consultations",
            link_id="req-1",
        )
        defaults.update(kwargs)
        return CreateNotificationRequest(**defaults)

    # ── Створення сповіщень ───────────────────────────────────────────────────

    @pytest.mark.asyncio
    async def test_create_returns_id(self):
        """
        Метод create() повертає словник з полем 'id',
        і що це поле є валідним UUID 
        """
        svc = NotificationService()
        conn, cur = _make_conn_mock()
        with patch.object(svc, "connect", AsyncMock(return_value=conn)):
            result = await svc.create(self.make_data())
        assert "id" in result
        assert len(result["id"]) == 36  

    @pytest.mark.asyncio
    async def test_create_executes_insert(self):
        """
        create() дійсно виконує INSERT INTO notifications
        """
        svc = NotificationService()
        conn, cur = _make_conn_mock()
        with patch.object(svc, "connect", AsyncMock(return_value=conn)):
            await svc.create(self.make_data())
        cur.execute.assert_awaited()
        call_args = cur.execute.call_args[0]
        assert "INSERT INTO notifications" in call_args[0]


    @pytest.mark.asyncio
    async def test_get_unread_returns_list(self):
        """
        get_unread() повертає список сповіщень правильної структури
        """
        svc = NotificationService()
        ts = datetime.now(tz=timezone.utc)
        # Рядок відповідає структурі таблиці notifications:
        # (id, type, title, body, link_type, link_id, created_at)
        fake_rows = [
            ("id-1", "consultation_request", "Title", "Body", "consultations", "ref-1", ts),
        ]
        conn, cur = _make_conn_mock(fetchall=fake_rows)
        with patch.object(svc, "connect", AsyncMock(return_value=conn)):
            result = await svc.get_unread("user-1")
        assert len(result) == 1
        assert result[0]["id"] == "id-1"
        assert result[0]["type"] == "consultation_request"
        assert "created_at" in result[0]

    @pytest.mark.asyncio
    async def test_get_unread_empty(self):
        """
        get_unread() повертає порожній список
        якщо у користувача немає непрочитаних сповіщень
        """
        svc = NotificationService()
        conn, cur = _make_conn_mock(fetchall=[])
        with patch.object(svc, "connect", AsyncMock(return_value=conn)):
            result = await svc.get_unread("user-1")
        assert result == []


    @pytest.mark.asyncio
    async def test_mark_read_single_notification(self):
        """
        ark_read() з конкретним notification_id
        виконує UPDATE з фільтром по id сповіщення
        """
        svc = NotificationService()
        conn, cur = _make_conn_mock()
        with patch.object(svc, "connect", AsyncMock(return_value=conn)):
            await svc.mark_read("user-1", "notif-1")
        call_args = cur.execute.call_args[0]
        assert "UPDATE notifications SET is_read=TRUE" in call_args[0]
        assert "notif-1" in call_args[1]

    @pytest.mark.asyncio
    async def test_mark_read_all_notifications(self):
        """
        mark_read() без notification_id (None)
        позначає всі сповіщення користувача як прочитані
        """
        svc = NotificationService()
        conn, cur = _make_conn_mock()
        with patch.object(svc, "connect", AsyncMock(return_value=conn)):
            await svc.mark_read("user-1", None)  # None = позначити всі
        call_args = cur.execute.call_args[0]
        assert "notification_id" not in call_args[0].lower() or "notif" not in call_args[0]


    @pytest.mark.asyncio
    async def test_get_count_returns_int(self):
        """
        get_count() повертає ціле число непрочитаних сповіщень
        """
        svc = NotificationService()
        conn, cur = _make_conn_mock(fetchone=(5,))
        with patch.object(svc, "connect", AsyncMock(return_value=conn)):
            count = await svc.get_count("user-1")
        assert count == 5

    @pytest.mark.asyncio
    async def test_get_count_empty_returns_zero(self):
        """
        get_count() повертає 0 якщо fetchone() повернув None
        """
        svc = NotificationService()
        conn, cur = _make_conn_mock(fetchone=None)
        with patch.object(svc, "connect", AsyncMock(return_value=conn)):
            count = await svc.get_count("user-1")
        assert count == 0
