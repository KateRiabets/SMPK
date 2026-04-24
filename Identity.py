import re
from contextlib import asynccontextmanager
import uuid
import hashlib
import bcrypt
import os
import psycopg
from psycopg_pool import AsyncConnectionPool
import jwt
from datetime import datetime, timedelta, timezone
from fastapi import FastAPI, HTTPException, Query, Depends, Request
from fastapi.responses import JSONResponse
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from pydantic import BaseModel
import uvicorn
from dotenv import load_dotenv
from typing import Optional

JWT_SECRET      = os.getenv("JWT_SECRET", "change-me-in-production-please")
JWT_ALGORITHM   = "HS256"
ACCESS_TTL_MIN  = 15          # access token — 15 хвилин
REFRESH_TTL_DAYS = 7          # refresh token — 7 днів

def create_access_token(user_id: str, roles: list) -> str:
    payload = {
        "sub":   user_id,
        "roles": roles,
        "exp":   datetime.now(tz=timezone.utc) + timedelta(minutes=ACCESS_TTL_MIN),
        "type":  "access",
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)

def create_refresh_token(user_id: str) -> str:
    payload = {
        "sub":  user_id,
        "exp":  datetime.now(tz=timezone.utc) + timedelta(days=REFRESH_TTL_DAYS),
        "type": "refresh",
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)

def verify_token(token: str, token_type: str = "access") -> dict:
    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
        if payload.get("type") != token_type:
            raise HTTPException(status_code=401, detail="Невірний тип токена")
        return payload
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Токен прострочений")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="Невірний токен")

security = HTTPBearer(auto_error=False)

def get_current_user(credentials: HTTPAuthorizationCredentials = Depends(security)) -> dict:
    if not credentials:
        raise HTTPException(status_code=401, detail="Необхідна авторизація")
    return verify_token(credentials.credentials)
from pathlib import Path
from fastapi.middleware.cors import CORSMiddleware
load_dotenv(Path(__file__).resolve().parent / ".env")

PG_HOST = os.getenv("PG_HOST")
PG_PORT = int(os.getenv("PG_PORT"))
PG_USER = os.getenv("PG_USER")
PG_PASSWORD = os.getenv("PG_PASSWORD")
TARGET_DB = os.getenv("IDENTITY_DB")


# ─────────────────────────────────────────────────────────────────────────────
# СХЕМИ
# ─────────────────────────────────────────────────────────────────────────────
class RegisterRequest(BaseModel):
    full_name: str
    email: str
    password: str
    role_code: str
    group_name: Optional[str] = None
    department: Optional[str] = None
    position: Optional[str] = None

class LoginRequest(BaseModel):
    email: str
    password: str

class TagCreate(BaseModel):
    name:  str
    color: Optional[str] = "#6366F1"  # hex колір

class TagAssign(BaseModel):
    tag_ids: list[str]

class SubjectLinkUpsert(BaseModel):
    subject:     Optional[str] = None
    lesson_type: Optional[str] = None
    group_name:  Optional[str] = None
    url:         str

class ChangePasswordRequest(BaseModel):
    user_id:      str
    old_password: str
    new_password: str

class LinkKpiRequest(BaseModel):
    user_id: str
    kpi_lecturer_id: str

class UpdateUserRequest(BaseModel):
    full_name: Optional[str] = None
    email: Optional[str] = None
    is_active: Optional[bool] = None

class UpdateStudentRequest(BaseModel):
    group_name: Optional[str] = None

class UpdateTeacherRequest(BaseModel):
    department: Optional[str] = None
    position: Optional[str] = None
    kpi_lecturer_id: Optional[str] = None


# ─────────────────────────────────────────────────────────────────────────────
# APP
# ─────────────────────────────────────────────────────────────────────────────
@asynccontextmanager
async def lifespan(app):
    global _db_pool
    _db_pool = AsyncConnectionPool(
        f"host={PG_HOST} port={PG_PORT} user={PG_USER} password={PG_PASSWORD} dbname={TARGET_DB}",
        min_size=2, max_size=10, open=False
    )
    await _db_pool.open()
    yield
    if _db_pool: await _db_pool.close()

app = FastAPI(title="Identity Service", lifespan=lifespan)

_db_pool: AsyncConnectionPool = None

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],  # конкретний origin для withCredentials
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ─────────────────────────────────────────────────────────────────────────────
# СЕРВІС
# ─────────────────────────────────────────────────────────────────────────────
class UserService:
    def __init__(self):
        self.conninfo = (
            f"host={PG_HOST} port={PG_PORT} "
            f"user={PG_USER} password={PG_PASSWORD} "
            f"dbname={TARGET_DB}"
        )

    async def connect(self):
        return await psycopg.AsyncConnection.connect(self.conninfo, autocommit=False)

    def hash_password(self, raw: str) -> str:
        """Хешуємо bcrypt з автоматичним salt."""
        return bcrypt.hashpw(raw.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")

    def hash_password_sha256(self, raw: str) -> str:
        """Залишаємо для перевірки старих паролів під час міграції."""
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def verify_password(self, raw: str, stored: str) -> bool:
        """Перевіряє пароль — підтримує і bcrypt і старий SHA-256."""
        if stored.startswith("$2b$") or stored.startswith("$2a$"):
            return bcrypt.checkpw(raw.encode("utf-8"), stored.encode("utf-8"))
        else:
            return stored == self.hash_password_sha256(raw)

    def validate_password(self, password: str):
        if not re.search(r"[A-ZА-ЯІЇЄҐ]", password):
            raise HTTPException(status_code=400, detail="Пароль має містити хоча б 1 велику літеру.")
        if not re.search(r"[a-zа-яіїєґ]", password):
            raise HTTPException(status_code=400, detail="Пароль має містити хоча б 1 малу літеру.")

    async def get_or_create_group(self, cur, group_name: str) -> str:
        await cur.execute("SELECT id FROM groups WHERE group_name = %s", (group_name,))
        row = await cur.fetchone()
        if row: return row[0]
        group_id = str(uuid.uuid4())
        await cur.execute(
            "INSERT INTO groups (id, group_name, faculty) VALUES (%s, %s, %s)",
            (group_id, group_name, None),
        )
        return group_id

    # ─────────────────────────────────────────────────────────────────────────────
    # ПЕРЕВІРКА РОЛІ
    # ─────────────────────────────────────────────────────────────────────────────
    async def check_is_admin(self, user_id: str):
        async with _db_pool.connection() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    "SELECT r.code FROM roles r JOIN user_roles ur ON ur.role_id = r.id WHERE ur.user_id = %s",
                    (user_id,),
                )
                roles = [r[0] for r in await cur.fetchall()]
        if "ADM" not in roles:
            raise HTTPException(status_code=403, detail="Доступ заборонено. Потрібна роль ADM.")

    # ─────────────────────────────────────────────────────────────────────────────
    # РЕЄСТРАЦІЯ
    # ─────────────────────────────────────────────────────────────────────────────
    async def register(self, data: RegisterRequest) -> dict:
        if not data.full_name or not data.email or not data.password:
            raise HTTPException(status_code=400, detail="Всі поля є обов'язковими.")
        if "@" not in data.email:
            raise HTTPException(status_code=400, detail="Некоректний email.")
        if data.role_code not in ("STU", "TEA", "ADM"):
            raise HTTPException(status_code=400, detail="Роль має бути STU, TEA або ADM.")
        if data.role_code == "STU" and not data.group_name:
            raise HTTPException(status_code=400, detail="Для студента обов'язкове поле group_name.")
        if data.role_code == "TEA" and (not data.department or not data.position):
            raise HTTPException(status_code=400, detail="Для викладача обов'язкові department та position.")

        self.validate_password(data.password)
        password_hash = self.hash_password(data.password)

        async with _db_pool.connection() as conn:
            async with conn.cursor() as cur:
                await cur.execute("SELECT 1 FROM users WHERE email = %s", (data.email,))
                if await cur.fetchone():
                    raise HTTPException(status_code=409, detail="Email вже зайнятий.")

                user_id = str(uuid.uuid4())
                await cur.execute(
                    "INSERT INTO users (id, full_name, email, password_hash, is_active) VALUES (%s, %s, %s, %s, %s)",
                    (user_id, data.full_name, data.email, password_hash, True),
                )

                await cur.execute("SELECT id FROM roles WHERE code = %s", (data.role_code,))
                role = await cur.fetchone()
                if not role:
                    raise HTTPException(status_code=400, detail=f"Роль '{data.role_code}' не знайдено.")
                await cur.execute("INSERT INTO user_roles (user_id, role_id) VALUES (%s, %s)", (user_id, role[0]))

                if data.role_code == "STU":
                    group_id = await self.get_or_create_group(cur, data.group_name)
                    await cur.execute(
                        "INSERT INTO students (id, user_id, group_id, student_id_number) VALUES (%s, %s, %s, %s)",
                        (str(uuid.uuid4()), user_id, group_id, None),
                    )
                elif data.role_code == "TEA":
                    await cur.execute(
                        "INSERT INTO teachers (id, user_id, department, position) VALUES (%s, %s, %s, %s)",
                        (str(uuid.uuid4()), user_id, data.department, data.position),
                    )
            await conn.commit()

        return {"user_id": user_id, "role": data.role_code}

    # ─────────────────────────────────────────────────────────────────────────────
    # ЛОГІН
    # ─────────────────────────────────────────────────────────────────────────────
    async def login(self, data: LoginRequest) -> dict:
        async with _db_pool.connection() as conn:
            async with conn.cursor() as cur:
                # Отримуємо користувача по email
                await cur.execute(
                    "SELECT id, full_name, is_active, password_hash FROM users WHERE email = %s",
                    (data.email,),
                )
                row = await cur.fetchone()
                if not row:
                    raise HTTPException(status_code=401, detail="Невірний email або пароль.")
                user_id, full_name, is_active, stored_hash = row
                if not is_active:
                    raise HTTPException(status_code=403, detail="Акаунт деактивовано.")

                # Перевіряємо пароль (bcrypt або старий SHA-256)
                if not self.verify_password(data.password, stored_hash):
                    raise HTTPException(status_code=401, detail="Невірний email або пароль.")

                # Міграція: якщо старий SHA-256 — перехешовуємо в bcrypt
                if not (stored_hash.startswith("$2b$") or stored_hash.startswith("$2a$")):
                    new_hash = self.hash_password(data.password)
                    await cur.execute(
                        "UPDATE users SET password_hash = %s WHERE id = %s",
                        (new_hash, user_id),
                    )
                    await conn.commit()

                await cur.execute(
                    "SELECT r.code FROM roles r JOIN user_roles ur ON ur.role_id = r.id WHERE ur.user_id = %s",
                    (user_id,),
                )
                roles = [r[0] for r in await cur.fetchall()]
        profile = await self.get_profile(str(user_id))
        access_token  = create_access_token(str(user_id), roles)
        refresh_token = create_refresh_token(str(user_id))
        return {
            "access_token":    access_token,
            "user_id":         str(user_id),
            "full_name":       full_name,
            "roles":           roles,
            "group_name":      profile.get("group_name"),
            "department":      profile.get("department"),
            "kpi_lecturer_id": profile.get("kpi_lecturer_id"),
            "_refresh_token":  refresh_token,  # відправляється як httpOnly cookie
        }

    # ─────────────────────────────────────────────────────────────────────────────
    # ПРОФІЛЬ
    # ─────────────────────────────────────────────────────────────────────────────
    async def get_profile(self, user_id: str) -> dict:
        async with _db_pool.connection() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    "SELECT id, full_name, email, is_active FROM users WHERE id = %s", (user_id,)
                )
                user = await cur.fetchone()
                if not user:
                    raise HTTPException(status_code=404, detail="Користувача не знайдено.")
                if not user[3]:
                    raise HTTPException(status_code=403, detail="Акаунт деактивовано.")

                await cur.execute(
                    "SELECT r.code FROM roles r JOIN user_roles ur ON ur.role_id = r.id WHERE ur.user_id = %s",
                    (user_id,),
                )
                roles = [r[0] for r in await cur.fetchall()]

                group_name = department = position = kpi_lecturer_id = None

                if "STU" in roles:
                    await cur.execute(
                        "SELECT g.group_name FROM students s JOIN groups g ON g.id = s.group_id WHERE s.user_id = %s",
                        (user_id,),
                    )
                    row = await cur.fetchone()
                    if row: group_name = row[0]
                elif "TEA" in roles:
                    await cur.execute(
                        "SELECT department, position, kpi_lecturer_id FROM teachers WHERE user_id = %s",
                        (user_id,),
                    )
                    row = await cur.fetchone()
                    if row: department, position, kpi_lecturer_id = row

        return {
            "user_id": user_id, "full_name": user[1], "email": user[2],
            "roles": roles, "group_name": group_name,
            "department": department, "position": position,
            "kpi_lecturer_id": kpi_lecturer_id,
        }

    # ─────────────────────────────────────────────────────────────────────────────
    # KPI ПРИВ'ЯЗКА
    # ─────────────────────────────────────────────────────────────────────────────
    async def link_kpi(self, user_id: str, kpi_lecturer_id: str) -> dict:
        async with _db_pool.connection() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    "UPDATE teachers SET kpi_lecturer_id = %s WHERE user_id = %s",
                    (kpi_lecturer_id, user_id),
                )
                if cur.rowcount == 0:
                    raise HTTPException(status_code=404, detail="Викладача не знайдено.")
            await conn.commit()
        return {"status": "linked", "kpi_lecturer_id": kpi_lecturer_id}

    async def get_teacher_by_kpi(self, kpi_lecturer_id: str) -> dict:
        async with _db_pool.connection() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    """SELECT t.user_id, u.full_name, t.department, t.position, t.kpi_lecturer_id
                       FROM teachers t JOIN users u ON u.id = t.user_id
                       WHERE t.kpi_lecturer_id = %s""",
                    (kpi_lecturer_id,),
                )
                row = await cur.fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Викладача не знайдено.")
        return {
            "user_id": str(row[0]), "full_name": row[1],
            "department": row[2], "position": row[3], "kpi_lecturer_id": row[4],
        }

    # ─────────────────────────────────────────────────────────────────────────────
    # ПОСИЛАННЯ НА ПРЕДМЕТИ (викладач)
    # ─────────────────────────────────────────────────────────────────────────────
    async def get_subject_links(self, teacher_id: str) -> list:
        async with _db_pool.connection() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    """SELECT id, subject, lesson_type, group_name, url, created_at
                       FROM teacher_subject_links
                       WHERE teacher_id = %s
                       ORDER BY subject NULLS LAST, lesson_type NULLS LAST, group_name NULLS LAST""",
                    (teacher_id,),
                )
                rows = await cur.fetchall()
        return [
            {"id": str(r[0]), "subject": r[1], "lesson_type": r[2],
             "group_name": r[3], "url": r[4], "created_at": r[5].isoformat()}
            for r in rows
        ]

    async def upsert_subject_link(self, teacher_id: str, data: SubjectLinkUpsert) -> dict:
        async with _db_pool.connection() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    """
                    SELECT id
                FROM teacher_subject_links
                WHERE teacher_id = %s
                  AND subject IS NOT DISTINCT FROM %s
                  AND lesson_type IS NOT DISTINCT FROM %s
                  AND group_name IS NOT DISTINCT FROM %s
                LIMIT 1
                """,
                    (teacher_id, data.subject, data.lesson_type, data.group_name),
                )
                row = await cur.fetchone()

                if row:
                    await cur.execute(
                        """
                        UPDATE teacher_subject_links
                        SET url = %s
                        WHERE id = %s
                        """,
                        (data.url, row[0]),
                    )
                else:
                    await cur.execute(
                        """
                        INSERT INTO teacher_subject_links
                            (teacher_id, subject, lesson_type, group_name, url)
                        VALUES (%s, %s, %s, %s, %s)
                        """,
                        (teacher_id, data.subject, data.lesson_type, data.group_name, data.url),
                    )

            await conn.commit()
        return {"status": "ok"}

    async def delete_subject_link(self, teacher_id: str, link_id: str) -> dict:
        async with _db_pool.connection() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    "DELETE FROM teacher_subject_links WHERE id = %s AND teacher_id = %s",
                    (link_id, teacher_id),
                )
            await conn.commit()
        return {"status": "deleted"}

    async def resolve_subject_link(self, teacher_id: str, subject: str, group_name: str, lesson_type: str = None) -> Optional[str]:
        """Знаходить посилання від конкретного до загального"""
        async with _db_pool.connection() as conn:
            async with conn.cursor() as cur:
                #Предмет + тип + конкретна група
                if lesson_type:
                    await cur.execute(
                        "SELECT url FROM teacher_subject_links WHERE teacher_id=%s AND subject=%s AND lesson_type=%s AND group_name=%s",
                        (teacher_id, subject, lesson_type, group_name),
                    )
                    row = await cur.fetchone()
                    if row: return row[0]
                #Предмет + тип + всі групи
                if lesson_type:
                    await cur.execute(
                        "SELECT url FROM teacher_subject_links WHERE teacher_id=%s AND subject=%s AND lesson_type=%s AND group_name IS NULL",
                        (teacher_id, subject, lesson_type),
                    )
                    row = await cur.fetchone()
                    if row: return row[0]
                #Предмет без типу + конкретна група
                await cur.execute(
                    "SELECT url FROM teacher_subject_links WHERE teacher_id=%s AND subject=%s AND lesson_type IS NULL AND group_name=%s",
                    (teacher_id, subject, group_name),
                )
                row = await cur.fetchone()
                if row: return row[0]
                #Предмет без типу + всі групи
                await cur.execute(
                    "SELECT url FROM teacher_subject_links WHERE teacher_id=%s AND subject=%s AND lesson_type IS NULL AND group_name IS NULL",
                    (teacher_id, subject),
                )
                row = await cur.fetchone()
                if row: return row[0]
                #Загальне посилання
                await cur.execute(
                    "SELECT url FROM teacher_subject_links WHERE teacher_id=%s AND subject IS NULL AND lesson_type IS NULL AND group_name IS NULL",
                    (teacher_id,),
                )
                row = await cur.fetchone()
                return row[0] if row else None

    # ─────────────────────────────────────────────────────────────────────────────
    # ЗМІНА ПАРОЛЯ
    # ─────────────────────────────────────────────────────────────────────────────
    async def change_password(self, data) -> dict:
        async with _db_pool.connection() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    "SELECT password_hash FROM users WHERE id = %s", (data.user_id,)
                )
                row = await cur.fetchone()
                if not row:
                    raise HTTPException(status_code=404, detail="Користувача не знайдено")
                if not self.verify_password(data.old_password, row[0]):
                    raise HTTPException(status_code=401, detail="Невірний поточний пароль")
                self.validate_password(data.new_password)
                new_hash = self.hash_password(data.new_password)
                await cur.execute(
                    "UPDATE users SET password_hash = %s WHERE id = %s",
                    (new_hash, data.user_id),
                )
            await conn.commit()
        return {"status": "ok"}

    # ─────────────────────────────────────────────────────────────────────────────
    # ПОШУК КОРИСТУВАЧІВ (для запрошень)
    # ─────────────────────────────────────────────────────────────────────────────
    async def search_users(self, q: str) -> list:
        """Пошук по ПІБ """
        async with _db_pool.connection() as conn:
            async with conn.cursor() as cur:
                # Пошук користувачів по ПІБ
                await cur.execute(
                    """
                    SELECT DISTINCT u.id, u.full_name, u.email
                    FROM users u
                    LEFT JOIN teachers t ON t.user_id = u.id
                    LEFT JOIN students s ON s.user_id = u.id
                    LEFT JOIN groups   g ON g.id = s.group_id
                    WHERE u.is_active = TRUE AND (
                        u.full_name  ILIKE %s OR
                        t.department ILIKE %s OR
                        g.group_name ILIKE %s
                    )
                    ORDER BY u.full_name LIMIT 30
                    """,
                    (f"%{q}%", f"%{q}%", f"%{q}%"),
                )
                users = await cur.fetchall()
                if not users:
                    return []

                result = []
                for uid, full_name, email in users:
                    # Ролі
                    await cur.execute(
                        "SELECT r.code FROM roles r JOIN user_roles ur ON r.id=ur.role_id WHERE ur.user_id=%s",
                        (uid,),
                    )
                    roles = [r[0] for r in await cur.fetchall()]

                    group_name = department = kpi_lecturer_id = None
                    if "STU" in roles:
                        await cur.execute(
                            "SELECT g.group_name FROM students s JOIN groups g ON g.id=s.group_id WHERE s.user_id=%s",
                            (uid,),
                        )
                        row = await cur.fetchone()
                        if row: group_name = row[0]
                    elif "TEA" in roles:
                        await cur.execute(
                            "SELECT department, kpi_lecturer_id FROM teachers WHERE user_id=%s", (uid,),
                        )
                        row = await cur.fetchone()
                        if row:
                            department      = row[0]
                            kpi_lecturer_id = row[1]

                    result.append({
                        "user_id":         str(uid),
                        "full_name":       full_name,
                        "email":           email,
                        "roles":           roles,
                        "group_name":      group_name,
                        "department":      department,
                        "kpi_lecturer_id": kpi_lecturer_id,
                    })
        return result

    # ─────────────────────────────────────────────────────────────────────────────
    # КОРИСТУВАЧІ ПО ГРУПІ АБО КАФЕДРІ (для event service)
    # ─────────────────────────────────────────────────────────────────────────────
    async def get_users_by_group_or_dept(self, groups: list[str], departments: list[str]) -> list:
        async with _db_pool.connection() as conn:
            async with conn.cursor() as cur:
                result = []
                for group_name in groups:
                    await cur.execute(
                        """SELECT u.id FROM users u
                           JOIN students s ON s.user_id = u.id
                           JOIN groups g ON g.id = s.group_id
                           WHERE g.group_name = %s AND u.is_active = TRUE""",
                        (group_name,),
                    )
                    for row in await cur.fetchall():
                        result.append({"user_id": str(row[0])})
                for dept in departments:
                    await cur.execute(
                        """SELECT u.id FROM users u
                           JOIN teachers t ON t.user_id = u.id
                           WHERE t.department = %s AND u.is_active = TRUE""",
                        (dept,),
                    )
                    for row in await cur.fetchall():
                        result.append({"user_id": str(row[0])})
        return result

    # ─────────────────────────────────────────────────────────────────────────────
    # АДМІН - СПИСОК ВСІХ КОРИСТУВАЧІВ
    # ─────────────────────────────────────────────────────────────────────────────
    async def admin_get_users(self, admin_id: str) -> list:
        await self.check_is_admin(admin_id)
        async with _db_pool.connection() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    """
                    SELECT u.id, u.full_name, u.email, u.is_active,
                           array_agg(r.code ORDER BY r.code) AS roles
                    FROM users u
                    LEFT JOIN user_roles ur ON ur.user_id = u.id
                    LEFT JOIN roles r ON r.id = ur.role_id
                    GROUP BY u.id, u.full_name, u.email, u.is_active
                    ORDER BY u.full_name
                    """
                )
                rows = await cur.fetchall()

                result = []
                for row in rows:
                    uid, full_name, email, is_active, roles = row
                    roles = [r for r in (roles or []) if r]

                    extra = {}
                    if "STU" in roles:
                        await cur.execute(
                            "SELECT g.group_name FROM students s JOIN groups g ON g.id = s.group_id WHERE s.user_id = %s",
                            (uid,),
                        )
                        g = await cur.fetchone()
                        extra["group_name"] = g[0] if g else None
                    elif "TEA" in roles:
                        await cur.execute(
                            "SELECT department, position, kpi_lecturer_id FROM teachers WHERE user_id = %s",
                            (uid,),
                        )
                        t = await cur.fetchone()
                        if t:
                            extra["department"] = t[0]
                            extra["position"]   = t[1]
                            extra["kpi_lecturer_id"] = t[2]

                    result.append({
                        "user_id":   str(uid),
                        "full_name": full_name,
                        "email":     email,
                        "is_active": is_active,
                        "roles":     roles,
                        **extra,
                    })
        return result

    # ─────────────────────────────────────────────────────────────────────────────
    # АДМІН - ОНОВИТИ КОРИСТУВАЧА
    # ─────────────────────────────────────────────────────────────────────────────
    async def admin_update_user(self, admin_id: str, user_id: str, data: UpdateUserRequest) -> dict:
        await self.check_is_admin(admin_id)
        async with _db_pool.connection() as conn:
            async with conn.cursor() as cur:
                if data.full_name is not None:
                    await cur.execute("UPDATE users SET full_name = %s WHERE id = %s", (data.full_name, user_id))
                if data.email is not None:
                    await cur.execute("SELECT 1 FROM users WHERE email = %s AND id != %s", (data.email, user_id))
                    if await cur.fetchone():
                        raise HTTPException(status_code=409, detail="Email вже зайнятий.")
                    await cur.execute("UPDATE users SET email = %s WHERE id = %s", (data.email, user_id))
                if data.is_active is not None:
                    await cur.execute("UPDATE users SET is_active = %s WHERE id = %s", (data.is_active, user_id))
            await conn.commit()
        return {"status": "updated", "user_id": user_id}

    async def admin_update_student(self, admin_id: str, user_id: str, data: UpdateStudentRequest) -> dict:
        await self.check_is_admin(admin_id)
        async with _db_pool.connection() as conn:
            async with conn.cursor() as cur:
                if data.group_name is not None:
                    group_id = await self.get_or_create_group(cur, data.group_name)
                    await cur.execute("UPDATE students SET group_id = %s WHERE user_id = %s", (group_id, user_id))
            await conn.commit()
        return {"status": "updated", "user_id": user_id}

    async def admin_update_teacher(self, admin_id: str, user_id: str, data: UpdateTeacherRequest) -> dict:
        await self.check_is_admin(admin_id)
        async with _db_pool.connection() as conn:
            async with conn.cursor() as cur:
                if data.department is not None:
                    await cur.execute("UPDATE teachers SET department = %s WHERE user_id = %s", (data.department, user_id))
                if data.position is not None:
                    await cur.execute("UPDATE teachers SET position = %s WHERE user_id = %s", (data.position, user_id))
                if data.kpi_lecturer_id is not None:
                    await cur.execute("UPDATE teachers SET kpi_lecturer_id = %s WHERE user_id = %s", (data.kpi_lecturer_id, user_id))
            await conn.commit()
        return {"status": "updated", "user_id": user_id}

    # ─────────────────────────────────────────────────────────────────────────────
    # АДМІН - ВИДАЛИТИ КОРИСТУВАЧА
    # ─────────────────────────────────────────────────────────────────────────────
    async def admin_delete_user(self, admin_id: str, user_id: str) -> dict:
        await self.check_is_admin(admin_id)
        if admin_id == user_id:
            raise HTTPException(status_code=400, detail="Не можна видалити власний акаунт.")
        async with _db_pool.connection() as conn:
            async with conn.cursor() as cur:
                await cur.execute("DELETE FROM user_roles WHERE user_id = %s", (user_id,))
                await cur.execute("DELETE FROM students WHERE user_id = %s", (user_id,))
                await cur.execute("DELETE FROM teachers WHERE user_id = %s", (user_id,))
                await cur.execute("DELETE FROM users WHERE id = %s", (user_id,))
            await conn.commit()
        return {"status": "deleted", "user_id": user_id}


    # ─────────────────────────────────────────────────────────────────────────────
    # ТЕГИ
    # ─────────────────────────────────────────────────────────────────────────────
    async def get_all_tags(self) -> list:
        async with _db_pool.connection() as conn:
            async with conn.cursor() as cur:
                await cur.execute("SELECT id, name, color FROM tags ORDER BY name")
                rows = await cur.fetchall()
        return [{"id": str(r[0]), "name": r[1], "color": r[2]} for r in rows]

    async def create_tag(self, data: TagCreate) -> dict:
        async with _db_pool.connection() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    "INSERT INTO tags (name, color) VALUES (%s, %s) RETURNING id",
                    (data.name.strip(), data.color),
                )
                row = await cur.fetchone()
            await conn.commit()
        return {"id": str(row[0]), "name": data.name, "color": data.color}

    async def delete_tag(self, tag_id: str) -> dict:
        async with _db_pool.connection() as conn:
            async with conn.cursor() as cur:
                await cur.execute("DELETE FROM tags WHERE id = %s", (tag_id,))
            await conn.commit()
        return {"deleted": tag_id}

    async def get_teacher_tags(self, user_id: str) -> list:
        async with _db_pool.connection() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    """SELECT t.id, t.name, t.color FROM tags t
                       JOIN teacher_tags tt ON tt.tag_id = t.id
                       WHERE tt.user_id = %s ORDER BY t.name""",
                    (user_id,),
                )
                rows = await cur.fetchall()
        return [{"id": str(r[0]), "name": r[1], "color": r[2]} for r in rows]

    async def assign_tags(self, user_id: str, tag_ids: list) -> dict:
        async with _db_pool.connection() as conn:
            async with conn.cursor() as cur:
                await cur.execute("DELETE FROM teacher_tags WHERE user_id = %s", (user_id,))
                for tid in tag_ids:
                    await cur.execute(
                        "INSERT INTO teacher_tags (user_id, tag_id) VALUES (%s, %s) ON CONFLICT DO NOTHING",
                        (user_id, tid),
                    )
            await conn.commit()
        return {"user_id": user_id, "tag_ids": tag_ids}

    async def search_teachers_by_tag(self, tag_id: str) -> list:
        async with _db_pool.connection() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    """SELECT u.id, u.full_name, u.email, t.department, t.position, t.kpi_lecturer_id
                       FROM users u
                       JOIN teacher_tags tt ON tt.user_id = u.id
                       JOIN teachers t ON t.user_id = u.id
                       WHERE tt.tag_id = %s AND u.is_active = TRUE
                       ORDER BY u.full_name""",
                    (tag_id,),
                )
                rows = await cur.fetchall()
        return [{"user_id": str(r[0]), "full_name": r[1], "email": r[2],
                 "department": r[3], "position": r[4], "kpi_lecturer_id": r[5]}
                for r in rows]


service = UserService()


# ─────────────────────────────────────────────────────────────────────────────
# ЕНДПОІНТИ - AUTH
# ─────────────────────────────────────────────────────────────────────────────
@app.get("/health")
async def health():
    return {"status": "ok"}

@app.post("/register")
async def register(data: RegisterRequest):
    result = await service.register(data)
    return {"message": "Користувача створено.", **result}

@app.post("/auth/login")
@app.post("/login")  
async def login(data: LoginRequest):
    result = await service.login(data)
    refresh_token = result.pop("_refresh_token", None)
    response = JSONResponse(content={"message": "Успішна авторизація.", **result})
    if refresh_token:
        response.set_cookie(
            key="refresh_token",
            value=refresh_token,
            httponly=True,
            secure=False,
            samesite="lax",
            max_age=7 * 24 * 3600,
            path="/",
        )
    return response

@app.post("/auth/refresh")
async def refresh_token_endpoint(request: Request):
    token = request.cookies.get("refresh_token")
    if not token:
        raise HTTPException(status_code=401, detail="Refresh token відсутній")
    payload = verify_token(token, token_type="refresh")
    user_id = payload["sub"]
    profile = await service.get_profile(user_id)
    access_token = create_access_token(user_id, profile["roles"])
    new_refresh   = create_refresh_token(user_id)
    response = JSONResponse(content={
        "access_token":    access_token,
        "user_id":         user_id,
        "full_name":       profile["full_name"],
        "roles":           profile["roles"],
        "group_name":      profile.get("group_name"),
        "department":      profile.get("department"),
        "kpi_lecturer_id": profile.get("kpi_lecturer_id"),
    })
    response.set_cookie(
        key="refresh_token",
        value=new_refresh,
        httponly=True,
        secure=False,
        samesite="lax",
        max_age=7 * 24 * 3600,
        path="/",
    )
    return response

@app.post("/auth/logout")
async def logout():
    response = JSONResponse(content={"status": "logged out"})
    response.delete_cookie("refresh_token", path="/")
    return response

@app.get("/users/{user_id}/role")
async def get_user_role(user_id: str):
    profile = await service.get_profile(user_id)
    return {"user_id": user_id, "roles": profile["roles"]}

@app.get("/users/{user_id}/profile")
async def get_user_profile(user_id: str):
    return await service.get_profile(user_id)


# ─────────────────────────────────────────────────────────────────────────────
# ЕНДПОІНТИ - KPI
# ─────────────────────────────────────────────────────────────────────────────
@app.post("/teachers/link-kpi")
async def link_kpi(data: LinkKpiRequest):
    return await service.link_kpi(data.user_id, data.kpi_lecturer_id)

@app.get("/teachers/by-kpi/{kpi_lecturer_id}")
async def get_teacher_by_kpi(kpi_lecturer_id: str):
    return await service.get_teacher_by_kpi(kpi_lecturer_id)


# ─────────────────────────────────────────────────────────────────────────────
# ЕНДПОІНТИ - ПОСИЛАННЯ НА ПРЕДМЕТ
# ─────────────────────────────────────────────────────────────────────────────


@app.get("/teachers/{teacher_id}/subject-links/resolve")
async def resolve_subject_link(teacher_id: str, subject: str = Query(...), group_name: str = Query(""), lesson_type: str = Query("")):
    url = await service.resolve_subject_link(teacher_id, subject, group_name or None, lesson_type or None)
    return {"url": url}

@app.get("/teachers/{teacher_id}/subject-links")
async def get_subject_links(teacher_id: str):
    return await service.get_subject_links(teacher_id)

@app.put("/teachers/{teacher_id}/subject-links")
async def upsert_subject_link(teacher_id: str, data: SubjectLinkUpsert):
    return await service.upsert_subject_link(teacher_id, data)

@app.delete("/teachers/{teacher_id}/subject-links/{link_id}")
async def delete_subject_link(teacher_id: str, link_id: str):
    return await service.delete_subject_link(teacher_id, link_id)

@app.post("/auth/change-password")
async def change_password(data: ChangePasswordRequest):
    return await service.change_password(data)

@app.post("/users/batch-names")
async def batch_user_names(user_ids: list[str]):
    if not user_ids:
        return {}
    async with _db_pool.connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute(
                "SELECT id, full_name FROM users WHERE id = ANY(%s::uuid[])",
                (user_ids,),
            )
            rows = await cur.fetchall()
    return {str(r[0]): r[1] for r in rows}

@app.get("/users/by-group-or-dept")
async def get_users_by_group_or_dept(groups: str = "", departments: str = ""):
    groups_list = [g.strip() for g in groups.split(",") if g.strip()]
    depts_list  = [d.strip() for d in departments.split(",") if d.strip()]
    return await service.get_users_by_group_or_dept(groups_list, depts_list)
@app.get("/users/search")
async def search_users(q: str = Query(..., min_length=2)):
    return await service.search_users(q)

# ─────────────────────────────────────────────────────────────────────────────
# ЕНДПОІНТИ - АДМІН
# ─────────────────────────────────────────────────────────────────────────────
@app.get("/admin/users")
async def admin_get_users(admin_id: str):
    return await service.admin_get_users(admin_id)

@app.patch("/admin/users/{user_id}")
async def admin_update_user(admin_id: str, user_id: str, data: UpdateUserRequest):
    return await service.admin_update_user(admin_id, user_id, data)

@app.patch("/admin/students/{user_id}")
async def admin_update_student(admin_id: str, user_id: str, data: UpdateStudentRequest):
    return await service.admin_update_student(admin_id, user_id, data)

@app.patch("/admin/teachers/{user_id}")
async def admin_update_teacher(admin_id: str, user_id: str, data: UpdateTeacherRequest):
    return await service.admin_update_teacher(admin_id, user_id, data)

@app.delete("/admin/users/{user_id}")
async def admin_delete_user(admin_id: str, user_id: str):
    return await service.admin_delete_user(admin_id, user_id)



# ── Теги ─────────────────────────────────────────────────────────────────────
@app.get("/tags")
async def get_all_tags():
    return await service.get_all_tags()

@app.post("/tags")
async def create_tag(data: TagCreate):
    return await service.create_tag(data)

@app.delete("/tags/{tag_id}")
async def delete_tag(tag_id: str):
    return await service.delete_tag(tag_id)

@app.get("/teachers/{user_id}/tags")
async def get_teacher_tags(user_id: str):
    return await service.get_teacher_tags(user_id)

@app.put("/teachers/{user_id}/tags")
async def assign_tags(user_id: str, data: TagAssign):
    return await service.assign_tags(user_id, data.tag_ids)

@app.get("/tags/{tag_id}/teachers")
async def search_teachers_by_tag(tag_id: str):
    return await service.search_teachers_by_tag(tag_id)

if __name__ == "__main__":
    uvicorn.run("Identity:app", host="0.0.0.0", port=8000, reload=True)
