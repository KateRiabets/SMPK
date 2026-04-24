from contextlib import asynccontextmanager
import asyncio
from datetime import datetime, timedelta
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import google_auth, google_calendar, kpi_schedule, webhooks
from app.services.kpi_schedule import KpiScheduleService

_kpi = KpiScheduleService()

async def _warm_kpi_cache():
    """
    Прогрів кешу розкладу КПІ для поточного і наступних 3 тижнів
    """
    try:
        groups   = await _kpi.get_all_groups()
        teachers = await _kpi.get_all_teachers()
        now      = datetime.now()
        mon = now - timedelta(days=now.weekday())
        mon = mon.replace(hour=0, minute=0, second=0, microsecond=0)
        weeks = [mon + timedelta(weeks=i) for i in range(4)]
        print(f"[KPI Cache] Прогрів: {len(groups)} груп, {len(teachers)} викладачів, {len(weeks)} тижнів")
        # тільки перші 200 груп і 100 викладачів щоб не перевантажувати
        for g in groups[:200]:
            for w in weeks:
                try:
                    await _kpi.get_group_schedule(g["id"], w)
                    await asyncio.sleep(0.05)  # 50ms між запитами
                except Exception:
                    pass
        print("[KPI Cache] Прогрів завершено")
    except Exception as e:
        print(f"[KPI Cache] Помилка: {e}")

async def _cache_refresh_loop():
    """
    Оновлення кешу раз на 6 годин
    """
    while True:
        await asyncio.sleep(6 * 3600)
        await _warm_kpi_cache()

@asynccontextmanager
async def lifespan(app: FastAPI):
    asyncio.create_task(_warm_kpi_cache())
    # Запуск фонового циклу оновлення
    task = asyncio.create_task(_cache_refresh_loop())
    yield
    task.cancel()


app = FastAPI(
    title="Integration Service",
    description="Синхронізація з Google Calendar та розкладом КПІ",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(google_auth.router,     prefix="/api/v1/google/auth",     tags=["Google OAuth"])
app.include_router(google_calendar.router, prefix="/api/v1/google/calendar", tags=["Google Calendar"])
app.include_router(kpi_schedule.router,    prefix="/api/v1/kpi",             tags=["KPI Schedule"])
app.include_router(webhooks.router,        prefix="/api/v1/webhooks",        tags=["Webhooks"])


@app.get("/health")
async def health():
    return {"status": "ok", "service": "integration"}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("integration:app", host="0.0.0.0", port=8004, reload=True)