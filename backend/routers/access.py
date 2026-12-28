import html
import logging
from datetime import date, datetime

from fastapi import APIRouter, Depends, Header
from sqlalchemy.ext.asyncio import AsyncSession

from backend import access as pkg
from backend.auth import get_or_create_user, require_user
from backend.config import TEACHER_CHAT_ID
from backend.database import get_session
from backend.models import Access
from backend.schemas import AccessClaimRequest, AccessOut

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
    row = await session.get(Access, user.id)
    if not row:
        row = Access(user_id=user.id)
        session.add(row)
    first_time = not row.claimed_at
    row.claimed_at = datetime.utcnow()
    row.payer_name = body.payer_name.strip()
    await session.commit()

    if first_time:
        from bot.main import bot

        if bot:
            who = f"@{user.username}" if user.username else user.full_name or str(user.id)
            try:
                await bot.send_message(
                    TEACHER_CHAT_ID,
                    f"💳 Заявка на доступ: {html.escape(who)}\nИмя в Kaspi: {html.escape(row.payer_name)}\n"
                    "Проверьте оплату и откройте доступ в админке мини-приложения.",
                )
            except Exception:
                logger.exception("Claim notification failed")
    return _out(row)
