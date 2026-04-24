import uuid
import os
import uvicorn
import psycopg
import httpx
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from datetime import datetime
from typing import Optional
from dotenv import load_dotenv

load_dotenv()

PG_HOST     = os.getenv("PG_HOST", "localhost")
PG_PORT     = int(os.getenv("PG_PORT", 5432))
PG_USER     = os.getenv("PG_USER", "postgres")
PG_PASSWORD = os.getenv("PG_PASSWORD", "")
TARGET_DB   = os.getenv("NOTIFICATIONS_DB", "notifications_db")

app = FastAPI(title="Notification Service")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_credentials=True,
                   allow_methods=["*"], allow_headers=["*"])

# =========================
# СХЕМИ
# =========================
class CreateNotificationRequest(BaseModel):
    user_id:    str
    type:       str        # consultation_request | consultation_approved |
                           # consultation_rejected | event_invite
    title:      str
    body:       str
    link_type:  Optional[str] = None   # consultations | events | calendar
    link_id:    Optional[str] = None   # id події або заявки

# =========================
# СЕРВІС
# =========================
class NotificationService:
    async def connect(self):
        return await psycopg.AsyncConnection.connect(
            f"host={PG_HOST} port={PG_PORT} user={PG_USER} "
            f"password={PG_PASSWORD} dbname={TARGET_DB}",
            autocommit=False,
        )

    async def create(self, data: CreateNotificationRequest) -> dict:
        nid = str(uuid.uuid4())
        async with await self.connect() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    """INSERT INTO notifications
                       (id, user_id, type, title, body, link_type, link_id, is_read, created_at)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,FALSE,now())""",
                    (nid, data.user_id, data.type, data.title,
                     data.body, data.link_type, data.link_id),
                )
            await conn.commit()
        return {"id": nid}

    async def get_unread(self, user_id: str) -> list:
        async with await self.connect() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    """SELECT id, type, title, body, link_type, link_id, created_at
                       FROM notifications
                       WHERE user_id=%s AND is_read=FALSE
                       ORDER BY created_at DESC
                       LIMIT 50""",
                    (user_id,),
                )
                rows = await cur.fetchall()
        return [
            {"id": str(r[0]), "type": r[1], "title": r[2], "body": r[3],
             "link_type": r[4], "link_id": r[5],
             "created_at": r[6].isoformat()}
            for r in rows
        ]

    async def mark_read(self, user_id: str, notification_id: Optional[str] = None):
        async with await self.connect() as conn:
            async with conn.cursor() as cur:
                if notification_id:
                    await cur.execute(
                        "UPDATE notifications SET is_read=TRUE WHERE id=%s AND user_id=%s",
                        (notification_id, user_id),
                    )
                else:
                    # Позначити всі
                    await cur.execute(
                        "UPDATE notifications SET is_read=TRUE WHERE user_id=%s",
                        (user_id,),
                    )
            await conn.commit()

    async def get_count(self, user_id: str) -> int:
        async with await self.connect() as conn:
            async with conn.cursor() as cur:
                await cur.execute(
                    "SELECT COUNT(*) FROM notifications WHERE user_id=%s AND is_read=FALSE",
                    (user_id,),
                )
                row = await cur.fetchone()
        return row[0] if row else 0

service = NotificationService()

# =========================
# ЕНДПОІНТИ
# =========================
@app.get("/health")
async def health():
    return {"status": "ok", "service": "notification"}

@app.post("/notifications")
async def create_notification(data: CreateNotificationRequest):
    return await service.create(data)

@app.get("/notifications/unread")
async def get_unread(user_id: str = Query(...)):
    return await service.get_unread(user_id)

@app.get("/notifications/count")
async def get_count(user_id: str = Query(...)):
    return {"count": await service.get_count(user_id)}

@app.patch("/notifications/read")
async def mark_read(user_id: str = Query(...), notification_id: Optional[str] = Query(None)):
    await service.mark_read(user_id, notification_id)
    return {"status": "ok"}

if __name__ == "__main__":
    uvicorn.run("notification_service:app", host="0.0.0.0", port=8006, reload=True)
