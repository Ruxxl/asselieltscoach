"""Определение текущего пользователя по Telegram WebApp initData + создание User при первом визите."""

from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from backend.config import ADMIN_USERNAMES
from backend.models import User
from backend.telegram_auth import parse_init_data


def is_admin(username: str | None) -> bool:
    return (username or "").lower() in ADMIN_USERNAMES


async def get_or_create_user(session: AsyncSession, init_data: str | None) -> User | None:
    """Мягкая идентификация: без валидного initData возвращает None, не падает с ошибкой."""
    tg_user = parse_init_data(init_data)
    if not tg_user:
        return None
    user = await session.get(User, tg_user["id"])
    if user:
        # Ник в Telegram меняется, а по нему ищем, кому слать уведомления админам.
        if user.username != tg_user.get("username"):
            user.username = tg_user.get("username")
            await session.commit()
        return user

    user = User(
        id=tg_user["id"],
        username=tg_user.get("username"),
        full_name=" ".join(filter(None, [tg_user.get("first_name"), tg_user.get("last_name")])),
    )
    session.add(user)
    try:
        await session.commit()
    except IntegrityError:
        # Два параллельных запроса от одного нового пользователя (например, мини-апп при
        # первом открытии параллельно бьёт в несколько эндпоинтов) могли одновременно
        # попытаться создать одну и ту же строку — не ошибка, просто перечитываем её.
        await session.rollback()
        user = await session.get(User, tg_user["id"])
    return user


async def require_user(session: AsyncSession, init_data: str | None) -> User:
    """Строгая идентификация для операций с деньгами/владением курсом — без неё 401."""
    user = await get_or_create_user(session, init_data)
    if not user:
        raise HTTPException(
            status_code=401,
            detail="Не удалось определить пользователя Telegram. Открой мини-апп через бота в Telegram.",
        )
    return user


async def require_admin(session: AsyncSession, init_data: str | None) -> User:
    """Доступ к админке — только для ADMIN_USERNAMES (username берётся из подписанного initData)."""
    tg_user = parse_init_data(init_data)
    if not tg_user or not is_admin(tg_user.get("username")):
        raise HTTPException(status_code=403, detail="Доступ только для преподавателя")
    return await require_user(session, init_data)
