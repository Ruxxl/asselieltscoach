"""Пакет «курс + Speaking-тренажёр»: цена, срок и проверка доступа.

Kaspi-ссылка не сообщает об оплате, поэтому доступ открывает преподаватель в админке
(backend/routers/admin.py) — после заявки ученика «Я оплатил» или бесплатно.
"""

from datetime import date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.models import Access, SpeakingTopic

PRICE_KZT = 9900
MONTHS = 6
ACCESS_DURATION = timedelta(days=183)
PRICE_UNTIL = date(2027, 1, 7)
PAY_URL = "https://pay.kaspi.kz/pay/fsfw23hj"
FREE_TOPICS = 2


def is_active(access: Access | None) -> bool:
    return bool(access and access.expires_at and access.expires_at > datetime.utcnow())


async def has_access(session: AsyncSession, user_id: int | None) -> bool:
    return bool(user_id) and is_active(await session.get(Access, user_id))


async def free_topic_ids(session: AsyncSession) -> set[int]:
    """Первые активные темы по порядку открыты всем."""
    rows = await session.execute(
        select(SpeakingTopic.id)
        .where(SpeakingTopic.is_active == True)  # noqa: E712
        .order_by(SpeakingTopic.order, SpeakingTopic.id)
        .limit(FREE_TOPICS)
    )
    return set(rows.scalars().all())
