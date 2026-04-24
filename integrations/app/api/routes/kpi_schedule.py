from datetime import datetime

from fastapi import APIRouter, HTTPException, Query

from app.services.kpi_schedule import KpiScheduleService

router = APIRouter()
service = KpiScheduleService()


@router.get("/groups")
async def get_groups():
    try:
        return await service.get_all_groups()
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"КПІ API недоступний: {e}")


@router.get("/groups/search")
async def search_groups(q: str = Query(..., min_length=1)):
    try:
        return await service.search_groups(q)
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"КПІ API недоступний: {e}")


@router.get("/teachers")
async def get_teachers():
    try:
        return await service.get_all_teachers()
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"КПІ API недоступний: {e}")


@router.get("/schedule/group/{group_id}")
async def get_group_schedule(
    group_id:   str,
    week_start: datetime = Query(..., description="Початок тижня, напр. 2026-03-17T00:00:00"),
):
    try:
        return await service.get_group_schedule(group_id, week_start)
    except Exception as e:
        raise HTTPException(status_code=502, detail=str(e))


@router.get("/schedule/teacher/{teacher_id}")
async def get_teacher_schedule(
    teacher_id: str,
    week_start: datetime = Query(...),
):
    try:
        return await service.get_teacher_schedule(teacher_id, week_start)
    except Exception as e:
        raise HTTPException(status_code=502, detail=str(e))


@router.get("/schedule/busy-slots")
async def get_busy_slots(
    resource_type: str      = Query(..., description="group або teacher"),
    resource_id:   str      = Query(...),
    week_start:    datetime = Query(...),
):
    try:
        if resource_type == "group":
            data = await service.get_group_schedule(resource_id, week_start)
        elif resource_type == "teacher":
            data = await service.get_teacher_schedule(resource_id, week_start)
        else:
            raise HTTPException(
                status_code=400,
                detail="resource_type має бути 'group' або 'teacher'",
            )

        slots = service.extract_busy_slots(data, week_start)
        return [
            {
                "start":   s["start"].isoformat(),
                "end":     s["end"].isoformat(),
                "summary": s["summary"],
            }
            for s in slots
        ]
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=502, detail=str(e))