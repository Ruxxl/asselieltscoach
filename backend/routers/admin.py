import json
from datetime import datetime

from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend import access as pkg
from backend.auth import require_admin
from backend.database import get_session
from backend.models import Access, Course, CoursePurchase, Module, SpeakingSession, SpeakingTopic, User
from backend.routers.courses import _COURSE_OPTIONS
from backend.services import sheets
from backend.schemas import (
    AdminAccessIn,
    AdminCourseIn,
    AdminCoursePatch,
    AdminCourseStatOut,
    AdminSpeakingTopicIn,
    AdminSpeakingTopicPatch,
    AdminStatsOut,
    AdminUserOut,
    CourseOut,
    SpeakingTopicOut,
)

router = APIRouter(prefix="/api/admin", tags=["admin"])


@router.get("/me")
async def admin_me(
    x_telegram_init_data: str | None = Header(default=None),
    session: AsyncSession = Depends(get_session),
):
    """200 — админ (мини-апп показывает вкладку), иначе 403."""
    await require_admin(session, x_telegram_init_data)
    return {"status": "ok"}


@router.get("/stats", response_model=AdminStatsOut)
async def get_stats(
    x_telegram_init_data: str | None = Header(default=None),
    session: AsyncSession = Depends(get_session),
):
    await require_admin(session, x_telegram_init_data)

    total_users = (await session.execute(select(func.count()).select_from(User))).scalar_one()
    purchases_count = (await session.execute(select(func.count()).select_from(CoursePurchase))).scalar_one()
    total_sales = (
        await session.execute(select(func.coalesce(func.sum(CoursePurchase.price_paid), 0)))
    ).scalar_one()

    package_count, package_sales = (
        await session.execute(
            select(func.count(), func.coalesce(func.sum(Access.price_paid), 0)).where(Access.price_paid > 0)
        )
    ).one()

    by_course_rows = await session.execute(
        select(
            Course.code,
            Course.title,
            func.count(CoursePurchase.id),
            func.coalesce(func.sum(CoursePurchase.price_paid), 0),
        )
        .select_from(Course)
        .outerjoin(CoursePurchase, CoursePurchase.course_id == Course.id)
        .group_by(Course.id)
        .order_by(Course.order)
    )
    by_course = [
        AdminCourseStatOut(code=code, title=title, purchases_count=cnt, revenue_kzt=rev)
        for code, title, cnt, rev in by_course_rows.all()
    ]

    return AdminStatsOut(
        total_users=total_users,
        purchases_count=purchases_count + package_count,
        total_sales_kzt=total_sales + package_sales,
        by_course=by_course,
    )


@router.get("/users", response_model=list[AdminUserOut])
async def list_users(
    x_telegram_init_data: str | None = Header(default=None),
    session: AsyncSession = Depends(get_session),
):
    await require_admin(session, x_telegram_init_data)
    rows = await session.execute(
        select(User, func.count(CoursePurchase.id))
        .outerjoin(CoursePurchase, CoursePurchase.user_id == User.id)
        .group_by(User.id)
        .order_by(User.created_at.desc())
    )
    accesses = {a.user_id: a for a in (await session.execute(select(Access))).scalars().all()}
    out = []
    for user, owned_count in rows.all():
        item = AdminUserOut.model_validate(user)
        item.owned_courses_count = owned_count
        row = accesses.get(user.id)
        if row:
            item.access_until = row.expires_at if pkg.is_active(row) else None
            item.claimed_at = row.claimed_at
            item.payer_name = row.payer_name
        out.append(item)
    out.sort(key=lambda u: u.claimed_at is None)  # заявки «Я оплатил» — наверх
    return out


@router.post("/users/{user_id}/access")
async def set_user_access(
    user_id: int,
    payload: AdminAccessIn,
    x_telegram_init_data: str | None = Header(default=None),
    session: AsyncSession = Depends(get_session),
):
    """paid — оплата проверена, free — бесплатный доступ (оба на 6 месяцев), revoke — закрыть."""
    await require_admin(session, x_telegram_init_data)
    if not sheets.restored():
        raise HTTPException(status_code=503, detail="Данные из Google Таблицы ещё не загружены. Попробуйте через пару минут.")
    if not await session.get(User, user_id):
        raise HTTPException(status_code=404, detail="Ученик не найден")
    row = await session.get(Access, user_id)
    if not row:
        row = Access(user_id=user_id)
        session.add(row)
    now = datetime.utcnow()
    if payload.action == "revoke":
        row.expires_at = now
    elif pkg.is_active(row) and not row.claimed_at:
        # Повторное нажатие без новой заявки: не добавляем ещё 6 месяцев и вторую выручку.
        return {"status": "ok"}
    else:
        # Продление не съедает остаток действующего доступа.
        row.expires_at = (row.expires_at if pkg.is_active(row) else now) + pkg.ACCESS_DURATION
        row.source = payload.action
        if payload.action == "paid":
            row.price_paid = (row.price_paid or 0) + pkg.PRICE_KZT
    row.claimed_at = None
    await session.commit()
    return {"status": "ok"}


@router.post("/courses", response_model=CourseOut)
async def create_course(
    payload: AdminCourseIn,
    x_telegram_init_data: str | None = Header(default=None),
    session: AsyncSession = Depends(get_session),
):
    await require_admin(session, x_telegram_init_data)

    existing = await session.execute(select(Course.id).where(Course.code == payload.code.upper()))
    if existing.first():
        raise HTTPException(status_code=400, detail="Курс с таким кодом уже существует")

    course = Course(
        code=payload.code.upper(),
        title=payload.title,
        description=payload.description,
        price_kzt=payload.price_kzt,
        order=payload.order,
    )
    course.modules = [
        Module(kind=m.kind, title=m.title, lesson_count=m.lesson_count, order=m.order) for m in payload.modules
    ]
    session.add(course)
    await session.commit()
    # session.refresh() не подтягивает вложенное modules.lessons — сериализация Pydantic
    # синхронная и не может лениво его догрузить (MissingGreenlet). Перечитываем курс
    # тем же selectinload-запросом, что и остальные роутеры.
    result = await session.execute(select(Course).options(_COURSE_OPTIONS).where(Course.id == course.id))
    return CourseOut.model_validate(result.scalar_one())


@router.patch("/courses/{code}", response_model=CourseOut)
async def patch_course(
    code: str,
    payload: AdminCoursePatch,
    x_telegram_init_data: str | None = Header(default=None),
    session: AsyncSession = Depends(get_session),
):
    await require_admin(session, x_telegram_init_data)

    result = await session.execute(select(Course).options(_COURSE_OPTIONS).where(Course.code == code.upper()))
    course = result.scalar_one_or_none()
    if not course:
        raise HTTPException(status_code=404, detail="Курс не найден")

    if payload.title is not None:
        course.title = payload.title
    if payload.description is not None:
        course.description = payload.description
    if payload.price_kzt is not None:
        course.price_kzt = payload.price_kzt
    if payload.order is not None:
        course.order = payload.order

    if payload.modules is not None:
        existing_by_id = {m.id: m for m in course.modules}
        incoming_ids = {m.id for m in payload.modules if m.id is not None}
        # Модуль с реальными уроками (Lesson-записями) нельзя молча стереть через
        # этот список — иначе случайный пропуск модуля в форме уничтожит контент.
        for old_id, old_module in list(existing_by_id.items()):
            if old_id not in incoming_ids:
                if old_module.lessons:
                    raise HTTPException(
                        status_code=400,
                        detail=f"Нельзя удалить модуль «{old_module.title}» — в нём есть реальные уроки",
                    )
                course.modules.remove(old_module)
                await session.delete(old_module)
        for m in payload.modules:
            if m.id is not None and m.id in existing_by_id:
                mod = existing_by_id[m.id]
                mod.kind, mod.title, mod.lesson_count, mod.order = m.kind, m.title, m.lesson_count, m.order
            else:
                course.modules.append(Module(kind=m.kind, title=m.title, lesson_count=m.lesson_count, order=m.order))

    course_id = course.id
    await session.commit()
    result = await session.execute(select(Course).options(_COURSE_OPTIONS).where(Course.id == course_id))
    return CourseOut.model_validate(result.scalar_one())


@router.delete("/courses/{code}")
async def delete_course(
    code: str,
    x_telegram_init_data: str | None = Header(default=None),
    session: AsyncSession = Depends(get_session),
):
    await require_admin(session, x_telegram_init_data)

    result = await session.execute(select(Course).where(Course.code == code.upper()))
    course = result.scalar_one_or_none()
    if not course:
        raise HTTPException(status_code=404, detail="Курс не найден")

    has_purchases = await session.execute(
        select(CoursePurchase.id).where(CoursePurchase.course_id == course.id).limit(1)
    )
    if has_purchases.first():
        raise HTTPException(
            status_code=400, detail="Курс уже кто-то купил — удаление отключено, чтобы не потерять историю покупок"
        )

    await session.delete(course)
    await session.commit()
    return {"deleted": True}


_SPEAKING_PARTS = {"part1", "part2"}
_SPEAKING_CATEGORIES = {"permanent", "new", "other"}


def _topic_out(topic: SpeakingTopic) -> SpeakingTopicOut:
    return SpeakingTopicOut(
        id=topic.id,
        title=topic.title,
        question_text=topic.question_text,
        questions=json.loads(topic.questions_json) if topic.questions_json else [],
        part=topic.part or "part1",
        category=topic.category or "other",
        order=topic.order,
        is_active=topic.is_active,
    )


def _clean_questions(questions: list[str]) -> list[str]:
    return [q.strip() for q in questions if q and q.strip()]


def _check_part_category(part: str | None, category: str | None) -> None:
    if part is not None and part not in _SPEAKING_PARTS:
        raise HTTPException(status_code=400, detail="Часть должна быть part1 или part2")
    if category is not None and category not in _SPEAKING_CATEGORIES:
        raise HTTPException(status_code=400, detail="Неизвестная категория темы")


@router.get("/speaking-topics", response_model=list[SpeakingTopicOut])
async def list_speaking_topics(
    x_telegram_init_data: str | None = Header(default=None),
    session: AsyncSession = Depends(get_session),
):
    await require_admin(session, x_telegram_init_data)
    rows = await session.execute(select(SpeakingTopic).order_by(SpeakingTopic.order))
    return [_topic_out(t) for t in rows.scalars().all()]


@router.post("/speaking-topics", response_model=SpeakingTopicOut)
async def create_speaking_topic(
    payload: AdminSpeakingTopicIn,
    x_telegram_init_data: str | None = Header(default=None),
    session: AsyncSession = Depends(get_session),
):
    await require_admin(session, x_telegram_init_data)
    _check_part_category(payload.part, payload.category)
    questions = _clean_questions(payload.questions)
    topic = SpeakingTopic(
        title=payload.title,
        question_text=payload.question_text,
        questions_json=json.dumps(questions, ensure_ascii=False) if questions else None,
        part=payload.part,
        category=payload.category,
        order=payload.order,
        is_active=payload.is_active,
    )
    session.add(topic)
    await session.commit()
    await session.refresh(topic)
    return _topic_out(topic)


@router.patch("/speaking-topics/{topic_id}", response_model=SpeakingTopicOut)
async def patch_speaking_topic(
    topic_id: int,
    payload: AdminSpeakingTopicPatch,
    x_telegram_init_data: str | None = Header(default=None),
    session: AsyncSession = Depends(get_session),
):
    await require_admin(session, x_telegram_init_data)
    _check_part_category(payload.part, payload.category)
    topic = await session.get(SpeakingTopic, topic_id)
    if not topic:
        raise HTTPException(status_code=404, detail="Тема не найдена")
    if payload.title is not None:
        topic.title = payload.title
    if payload.question_text is not None:
        topic.question_text = payload.question_text
    if payload.questions is not None:
        questions = _clean_questions(payload.questions)
        topic.questions_json = json.dumps(questions, ensure_ascii=False) if questions else None
    if payload.part is not None:
        topic.part = payload.part
    if payload.category is not None:
        topic.category = payload.category
    if payload.order is not None:
        topic.order = payload.order
    if payload.is_active is not None:
        topic.is_active = payload.is_active
    await session.commit()
    return _topic_out(topic)


@router.delete("/speaking-topics/{topic_id}")
async def delete_speaking_topic(
    topic_id: int,
    x_telegram_init_data: str | None = Header(default=None),
    session: AsyncSession = Depends(get_session),
):
    await require_admin(session, x_telegram_init_data)
    topic = await session.get(SpeakingTopic, topic_id)
    if not topic:
        raise HTTPException(status_code=404, detail="Тема не найдена")
    used = await session.execute(select(SpeakingSession.id).where(SpeakingSession.topic_id == topic_id).limit(1))
    if used.first():
        raise HTTPException(
            status_code=400,
            detail="Тема уже использовалась в звонках — удаление отключено, вместо этого сними «активна»",
        )
    await session.delete(topic)
    await session.commit()
    return {"deleted": True}
