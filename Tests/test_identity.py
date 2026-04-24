"""
Identity Service відповідає за:
  - реєстрацію користувачів (студент / викладач / адмін)
  - логін і видачу JWT токенів
  - отримання профілю користувача
  - зміну пароля
  - адміністративне управління користувачами
  - прив'язку викладача до КПІ-ідентифікатора

Стратегія тестування:
  - Підключення до PostgreSQL замінено на AsyncMock (реальна БД не потрібна).
  - HTTP-запити до інших сервісів не виконуються.
  - Перевіряється бізнес-логіка: валідація вхідних даних, правильні HTTP-коди
    помилок, структура відповідей.
"""
import pytest
import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from unittest.mock import AsyncMock, MagicMock, patch
from datetime import datetime, timezone, timedelta
import jwt

import conftest  # noqa — виставляє env змінні перед імпортом сервісу
import Identity as identity_module
from Identity import (
    UserService,
    create_access_token,
    create_refresh_token,
    verify_token,
    RegisterRequest,
    LoginRequest,
    UpdateUserRequest,
    UpdateStudentRequest,
    UpdateTeacherRequest,
)
from fastapi import HTTPException


JWT_SECRET = "test-secret-key-that-is-long-enough-32b"
JWT_ALGORITHM = "HS256"



def make_service() -> UserService:
    """
    Новий екземпляр UserService для кожного тесту
    """
    return UserService()


def _make_async_conn_mock(fetchone_sequence=None, rowcount=1):
    cur = AsyncMock()
    cur.rowcount = rowcount
    if fetchone_sequence is not None:
        cur.fetchone = AsyncMock(side_effect=fetchone_sequence)
    else:
        cur.fetchone = AsyncMock(return_value=None)
    cur.fetchall = AsyncMock(return_value=[])
    cur.execute = AsyncMock()

    conn = AsyncMock()
    conn.__aenter__ = AsyncMock(return_value=conn)
    conn.__aexit__ = AsyncMock(return_value=False)
    conn.cursor = MagicMock()
    conn.cursor.return_value.__aenter__ = AsyncMock(return_value=cur)
    conn.cursor.return_value.__aexit__ = AsyncMock(return_value=False)
    conn.commit = AsyncMock()
    return conn, cur


# ─────────────────────────────────────────────────────────────────────────────
# JWT токени 
# ─────────────────────────────────────────────────────────────────────────────

def _make_pool_mock(conn):
    """Мок пулу БД — замінює глобальний _db_pool в Identity"""
    pool = MagicMock()
    cm = AsyncMock()
    cm.__aenter__ = AsyncMock(return_value=conn)
    cm.__aexit__ = AsyncMock(return_value=False)
    pool.connection = MagicMock(return_value=cm)
    return pool


class TestJwtTokens:

    def test_create_access_token_contains_fields(self):
        """
        Перевіряє що access token містить обов'язкові поля:
        sub(ідентифікатор користувача),roles(STU / TEA / ADM), type(рядок "access")
        """
        token = create_access_token("user-1", ["STU"])
        payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
        assert payload["sub"] == "user-1"
        assert payload["roles"] == ["STU"]
        assert payload["type"] == "access"

    def test_create_refresh_token_type(self):
        """
        refresh token містить type="refresh"
        """
        token = create_refresh_token("user-2")
        payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
        assert payload["sub"] == "user-2"
        assert payload["type"] == "refresh"

    def test_verify_token_ok(self):
        """
        Валідний access token успішно декодується
        і повертає правильний user_id в полі sub
        """
        token = create_access_token("user-3", ["TEA"])
        payload = verify_token(token, "access")
        assert payload["sub"] == "user-3"

    def test_verify_token_wrong_type_raises(self):
        """
        access token не можна використати як refresh і навпаки
        """
        token = create_access_token("user-3", [])
        with pytest.raises(HTTPException) as exc_info:
            verify_token(token, "refresh")  
        assert exc_info.value.status_code == 401

    def test_verify_expired_token_raises(self):
        """
        Прострочений токен відхиляється
        """
        payload = {
            "sub": "u",
            "roles": [],
            "exp": datetime.now(tz=timezone.utc) - timedelta(seconds=10),  # вже прострочений
            "type": "access",
        }
        token = jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)
        with pytest.raises(HTTPException) as exc_info:
            verify_token(token)
        assert exc_info.value.status_code == 401

    def test_verify_invalid_token_raises(self):
        """
        Рядок, який не є JWT токеном, відхиляється
        """
        with pytest.raises(HTTPException) as exc_info:
            verify_token("not.a.real.token")
        assert exc_info.value.status_code == 401


# ─────────────────────────────────────────────────────────────────────────────
# Хешування паролів
# ─────────────────────────────────────────────────────────────────────────────

class TestPasswordHashing:
    

    def test_bcrypt_round_trip(self):
        """
        Пароль, захешований bcrypt, успішно верифікується
        і  інший пароль не проходить перевірку
        """
        svc = make_service()
        hashed = svc.hash_password("MyPass1")
        assert svc.verify_password("MyPass1", hashed)       
        assert not svc.verify_password("WrongPass", hashed)  

    def test_sha256_legacy_verification(self):
        """
        Перевіряє підтримку старого формату SHA-256 при верифікації
        """
        import hashlib
        svc = make_service()
        raw = "MyPass1"
        sha_hash = hashlib.sha256(raw.encode()).hexdigest()
        assert svc.verify_password(raw, sha_hash)  

    def test_validate_password_requires_uppercase(self):
        """
        Мінімум 1 велика літера в паролі
        """
        svc = make_service()
        with pytest.raises(HTTPException) as exc_info:
            svc.validate_password("alllowercase1")  
        assert "велику літеру" in exc_info.value.detail

    def test_validate_password_requires_lowercase(self):
        """
        Мінімум 1 мала літера в паролі
        """
        svc = make_service()
        with pytest.raises(HTTPException) as exc_info:
            svc.validate_password("ALLUPPERCASE1")  
        assert "малу літеру" in exc_info.value.detail

    def test_validate_password_ok(self):
        """
        Коректний пароль  проходить валідацію 
        """
        svc = make_service()
        svc.validate_password("ValidPass1")  


# ─────────────────────────────────────────────────────────────────────────────
# Реєстрація користувача
# ─────────────────────────────────────────────────────────────────────────────

class TestUserServiceRegister:
    

    @pytest.mark.asyncio
    async def test_register_missing_fields_raises(self):
        """
        Реєстрація з порожніми обов'язковими полями
        (full_name, email, password) повертає HTTP 400
        """
        svc = make_service()
        data = RegisterRequest(full_name="", email="", password="", role_code="STU")
        with pytest.raises(HTTPException) as exc:
            await svc.register(data)
        assert exc.value.status_code == 400

    @pytest.mark.asyncio
    async def test_register_invalid_email_raises(self):
        """
        email без символу '@' відхиляється з HTTP 400
        """
        svc = make_service()
        data = RegisterRequest(
            full_name="Test", email="notanemail",
            password="Pass1", role_code="STU", group_name="ІП-31"
        )
        with pytest.raises(HTTPException) as exc:
            await svc.register(data)
        assert "email" in exc.value.detail.lower()

    @pytest.mark.asyncio
    async def test_register_invalid_role_raises(self):
        """
        Перевіряє що невідома роль (не STU / TEA / ADM) відхиляється
        """
        svc = make_service()
        data = RegisterRequest(
            full_name="Test", email="t@t.com",
            password="Pass1", role_code="XXX"  
        )
        with pytest.raises(HTTPException) as exc:
            await svc.register(data)
        assert exc.value.status_code == 400

    @pytest.mark.asyncio
    async def test_register_student_without_group_raises(self):
        """
        group_name є обов'язковим для ролі STU
        """
        svc = make_service()
        data = RegisterRequest(
            full_name="Test", email="t@t.com",
            password="Pass1", role_code="STU"  
        )
        with pytest.raises(HTTPException) as exc:
            await svc.register(data)
        assert "group_name" in exc.value.detail

    @pytest.mark.asyncio
    async def test_register_teacher_without_department_raises(self):
        """
        department і position є обов'язковими для ролі TEA
        """
        svc = make_service()
        data = RegisterRequest(
            full_name="Test", email="t@t.com", password="Pass1",
            role_code="TEA", department=None, position=None 
        )
        with pytest.raises(HTTPException) as exc:
            await svc.register(data)
        assert exc.value.status_code == 400

    @pytest.mark.asyncio
    async def test_register_duplicate_email_raises(self):
        """
        Спроба зареєструватись з вже існуючим email
        повертає HTTP 409 Conflict
        """
        svc = make_service()
        conn, cur = _make_async_conn_mock(fetchone_sequence=[(1,), None, None])
        with patch("Identity._db_pool", _make_pool_mock(conn)):
            data = RegisterRequest(
                full_name="Test", email="existing@test.com",
                password="Pass1", role_code="STU", group_name="ІП-31"
            )
            with pytest.raises(HTTPException) as exc:
                await svc.register(data)
            assert exc.value.status_code == 409


# ─────────────────────────────────────────────────────────────────────────────
# Логін
# ─────────────────────────────────────────────────────────────────────────────

class TestUserServiceLogin:

    @pytest.mark.asyncio
    async def test_login_user_not_found_raises(self):
        """
        Логін з неіснуючим email повертає HTTP 401
        """
        svc = make_service()
        conn, cur = _make_async_conn_mock(fetchone_sequence=[None])
        with patch("Identity._db_pool", _make_pool_mock(conn)):
            with pytest.raises(HTTPException) as exc:
                await svc.login(LoginRequest(email="no@one.com", password="P1"))
            assert exc.value.status_code == 401

    @pytest.mark.asyncio
    async def test_login_inactive_user_raises(self):
        """
        Деактивований акаунт (is_active=False) не може залогінитись
        """
        svc = make_service()
        import hashlib
        pw_hash = hashlib.sha256("Pass1".encode()).hexdigest()
        # Рядок з БД: (user_id, full_name, is_active=False, password_hash)
        conn, cur = _make_async_conn_mock(
            fetchone_sequence=[("uid-1", "Name", False, pw_hash)]
        )
        with patch("Identity._db_pool", _make_pool_mock(conn)):
            with pytest.raises(HTTPException) as exc:
                await svc.login(LoginRequest(email="t@t.com", password="Pass1"))
            assert exc.value.status_code == 403

    @pytest.mark.asyncio
    async def test_login_wrong_password_raises(self):
        """
        Введення неправильного пароля повертає HTTP 401
        """
        svc = make_service()
        correct_hash = svc.hash_password("CorrectPass1")
        conn, cur = _make_async_conn_mock(
            fetchone_sequence=[("uid-1", "Name", True, correct_hash)]
        )
        with patch("Identity._db_pool", _make_pool_mock(conn)):
            with pytest.raises(HTTPException) as exc:
                await svc.login(LoginRequest(email="t@t.com", password="WrongPass1"))
            assert exc.value.status_code == 401


# ─────────────────────────────────────────────────────────────────────────────
# Профіль користувача
# ─────────────────────────────────────────────────────────────────────────────

class TestUserServiceProfile:

    @pytest.mark.asyncio
    async def test_get_profile_user_not_found_raises(self):
        """
        Запит профілю неіснуючого користувача повертає HTTP 404
        """
        svc = make_service()
        conn, cur = _make_async_conn_mock(fetchone_sequence=[None])
        with patch("Identity._db_pool", _make_pool_mock(conn)):
            with pytest.raises(HTTPException) as exc:
                await svc.get_profile("nonexistent-id")
            assert exc.value.status_code == 404

    @pytest.mark.asyncio
    async def test_get_profile_inactive_raises(self):
        """
        Профіль деактивованого користувача недоступний
        """
        svc = make_service()
        conn, cur = _make_async_conn_mock(
            fetchone_sequence=[("uid", "Name", "mail@m.com", False)]
        )
        with patch("Identity._db_pool", _make_pool_mock(conn)):
            with pytest.raises(HTTPException) as exc:
                await svc.get_profile("uid")
            assert exc.value.status_code == 403

    @pytest.mark.asyncio
    async def test_get_profile_student_has_group_name(self):
        """
        Профіль студента містить поле group_name,
        отримане через JOIN з таблицями students і groups
       
        """
        svc = make_service()
        cur = AsyncMock()
       
        cur.fetchone = AsyncMock(side_effect=[
            ("uid", "Іван", "ivan@t.com", True),  
            ("ІП-31",),                           
        ])
        cur.fetchall = AsyncMock(return_value=[("STU",)])  
        cur.execute = AsyncMock()

        conn = AsyncMock()
        conn.__aenter__ = AsyncMock(return_value=conn)
        conn.__aexit__ = AsyncMock(return_value=False)
        conn.cursor = MagicMock()
        conn.cursor.return_value.__aenter__ = AsyncMock(return_value=cur)
        conn.cursor.return_value.__aexit__ = AsyncMock(return_value=False)
        conn.commit = AsyncMock()

        with patch("Identity._db_pool", _make_pool_mock(conn)):
            profile = await svc.get_profile("uid")

        assert profile["group_name"] == "ІП-31"
        assert "STU" in profile["roles"]


# ─────────────────────────────────────────────────────────────────────────────
# Адміністративні функції
# ─────────────────────────────────────────────────────────────────────────────

class TestUserServiceAdmin:

    @pytest.mark.asyncio
    async def test_check_is_admin_raises_if_not_admin(self):
        """
        Користувач без ролі ADM не може виконати адмін-дії
        """
        svc = make_service()
        conn, cur = _make_async_conn_mock()
        cur.fetchall = AsyncMock(return_value=[("STU",)])  
        with patch("Identity._db_pool", _make_pool_mock(conn)):
            with pytest.raises(HTTPException) as exc:
                await svc.check_is_admin("non-admin-id")
            assert exc.value.status_code == 403

    @pytest.mark.asyncio
    async def test_admin_delete_self_raises(self):
        """
        Адмін не може видалити власний акаунт
        """
        svc = make_service()
        # check_is_admin пропускаємо (мок) — тестуємо тільки логіку самовидалення
        with patch.object(svc, "check_is_admin", AsyncMock()):
            with pytest.raises(HTTPException) as exc:
                await svc.admin_delete_user("admin-id", "admin-id")  # однакові id
            assert exc.value.status_code == 400

    @pytest.mark.asyncio
    async def test_admin_update_duplicate_email_raises(self):
        """
        Адмін не може встановити email, який вже використовується
        іншим користувачем
        """
        svc = make_service()
        conn, cur = _make_async_conn_mock(fetchone_sequence=[(1,)])
        with patch.object(svc, "check_is_admin", AsyncMock()):
            with patch("Identity._db_pool", _make_pool_mock(conn)):
                with pytest.raises(HTTPException) as exc:
                    await svc.admin_update_user(
                        "admin", "user-1",
                        UpdateUserRequest(email="taken@t.com")
                    )
                assert exc.value.status_code == 409


# ─────────────────────────────────────────────────────────────────────────────
# Прив'язка КПІ-ідентифікатора до викладача
# ─────────────────────────────────────────────────────────────────────────────

class TestLinkKpi:

    @pytest.mark.asyncio
    async def test_link_kpi_teacher_not_found_raises(self):
        """
        Спроба прив'язати КПІ ID до неіснуючого викладача
        повертає HTTP 404
        """
        svc = make_service()
        conn, cur = _make_async_conn_mock()
        cur.rowcount = 0  # UPDATE не знайшов рядок
        with patch("Identity._db_pool", _make_pool_mock(conn)):
            with pytest.raises(HTTPException) as exc:
                await svc.link_kpi("unknown-uid", "kpi-123")
            assert exc.value.status_code == 404

    @pytest.mark.asyncio
    async def test_link_kpi_success(self):
        """
        Успішна прив'язка повертає статус "linked"
        і збережений kpi_lecturer_id
        """
        svc = make_service()
        conn, cur = _make_async_conn_mock()
        cur.rowcount = 1  # UPDATE успішно оновив рядок
        with patch("Identity._db_pool", _make_pool_mock(conn)):
            result = await svc.link_kpi("teacher-uid", "kpi-123")
        assert result["status"] == "linked"
        assert result["kpi_lecturer_id"] == "kpi-123"
