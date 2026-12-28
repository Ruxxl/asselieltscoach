from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from backend.access import has_access
from backend.auth import get_or_create_user
from backend.database import get_session
from backend.models import Course, CoursePurchase, LessonProgress, Module
from backend.schemas import CourseOut

router = APIRouter(prefix="/api/courses", tags=["courses"])

_COURSE_OPTIONS = selectinload(Course.modules).selectinload(Module.lessons)


async def _owned_course_ids(session: AsyncSession, user_id: int | None) -> set[int]:
    if not user_id:
        return set()
    result = await session.execute(select(CoursePurchase.course_id).where(CoursePurchase.user_id == user_id))
    return set(result.scalars().all())


async def _completed_lesson_ids(session: AsyncSession, user_id: int | None) -> set[int]:
    if not user_id:
        return set()
    result = await session.execute(select(LessonProgress.lesson_id).where(LessonProgress.user_id == user_id))
    return set(result.scalars().all())


def _to_out(course: Course, owned_ids: set[int], completed_ids: set[int], package: bool) -> CourseOut:
    out = CourseOut.model_validate(course)
    out.in_development = not any(module.lessons for module in course.modules)
    out.owned = course.id in owned_ids or (package and not out.in_development)

    total_real = 0
    completed_real = 0
    for module_out, module in zip(out.modules, course.modules):
        module_out.completed_lessons = sum(1 for lesson in module.lessons if lesson.id in completed_ids)
        total_real += len(module.lessons)
        completed_real += module_out.completed_lessons
    out.progress_percent = round(100 * completed_real / total_real) if total_real else None

    return out


@router.get("", response_model=list[CourseOut])
async def list_courses(
    x_telegram_init_data: str | None = Header(default=None),
    session: AsyncSession = Depends(get_session),
):
    user = await get_or_create_user(session, x_telegram_init_data)
    owned_ids = await _owned_course_ids(session, user.id if user else None)
    completed_ids = await _completed_lesson_ids(session, user.id if user else None)
    package = await has_access(session, user.id if user else None)
    result = await session.execute(select(Course).options(_COURSE_OPTIONS).order_by(Course.order))
    return [_to_out(c, owned_ids, completed_ids, package) for c in result.scalars().all()]


@router.get("/{code}", response_model=CourseOut)
async def get_course(
    code: str,
    x_telegram_init_data: str | None = Header(default=None),
    session: AsyncSession = Depends(get_session),
):
    result = await session.execute(
        select(Course).options(_COURSE_OPTIONS).where(Course.code == code.upper())
    )
    course = result.scalar_one_or_none()
    if not course:
        raise HTTPException(status_code=404, detail="Курс не найден")
    user = await get_or_create_user(session, x_telegram_init_data)
    owned_ids = await _owned_course_ids(session, user.id if user else None)
    completed_ids = await _completed_lesson_ids(session, user.id if user else None)
    package = await has_access(session, user.id if user else None)
    return _to_out(course, owned_ids, completed_ids, package)
