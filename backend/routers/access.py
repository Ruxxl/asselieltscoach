import html
import logging
from datetime import date, datetime

from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend import access as pkg
from backend.auth import get_or_create_user, require_user
from backend.config import ADMIN_USERNAMES
from backend.database import get_session
from backend.models import Access, User
from backend.schemas import AccessClaimRequest, AccessOut
from backend.services import sheets

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/access", tags=["access"])


def _out(row: Access | None) -> AccessOut:
    active = pkg.is_active(row)
    return AccessOut(
        active=active,
        expires_at=row.expires_at if active else None,
        pending=bool(row and row.claimed_at),
        price_kzt=pkg.PRICE_KZT,
        months=pkg.MONTHS,
        show_price_deadline=date.today() <= pkg.PRICE_UNTIL,
        pay_url=pkg.PAY_URL,
    )


@router.get("", response_model=AccessOut)
async def get_access(
    x_telegram_init_data: str | None = Header(default=None),
    session: AsyncSession = Depends(get_session),
):
    user = await get_or_create_user(session, x_telegram_init_data)
    return _out(await session.get(Access, user.id) if user else None)


@router.post("/claim", response_model=AccessOut)
async def claim_payment(
    body: AccessClaimRequest,
    x_telegram_init_data: str | None = Header(default=None),
    session: AsyncSession = Depends(get_session),
):
    """«Я оплатил»: доступ не открывает, только ставит заявку в очередь преподавателю."""
    user = await require_user(session, x_telegram_init_data)
    if not sheets.restored():
        raise HTTPException(status_code=503, detail="Данные ещё загружаются. Попробуйте через пару минут.")
    row = await session.get(Access, user.id)
    if not row:
        row = Access(user_id=user.id)
        session.add(row)
    first_time = not row.claimed_at
    row.claimed_at = datetime.utcnow()
    row.payer_name = body.payer_name
    await session.commit()

    if first_time:
        from bot.main import bot

        if bot:
            who = f"@{user.username}" if user.username else user.full_name or str(user.id)
            # Бот не может писать по нику — берём id админов из тех, кто уже открывал мини-апп.
            admin_ids = (
                await session.execute(select(User.id).where(func.lower(User.username).in_(ADMIN_USERNAMES)))
            ).scalars().all()
            if not admin_ids:
                logger.warning("Claim notification: no admin has opened the mini app yet")
            for admin_id in admin_ids:
                try:
                    await bot.send_message(
                        admin_id,
                        f"💳 Заявка на доступ: {html.escape(who)}\nИмя в Kaspi: {html.escape(row.payer_name)}\n"
                        "Проверьте оплату и откройте доступ в админке мини-приложения.",
                    )
                except Exception:
                    logger.exception("Claim notification failed for %s", admin_id)
    return _out(row)
