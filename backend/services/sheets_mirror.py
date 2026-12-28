"""Зеркало остальных таблиц в Google Таблицу: лист = таблица БД, строка = запись (key = id).

Ученики, покупки, прогресс и доступы пишутся в sheets.py в своём формате, здесь — всё остальное.
Строка читается из базы уже после commit, поэтому уходит целиком. Удалённые записи помечаются
deleted=1 (Apps Script строки не удаляет).
"""

import base64
import gzip
import logging
from datetime import datetime

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.models import (
    Course,
    Lesson,
    LessonQuestion,
    Module,
    NewsPost,
    SpeakingSession,
    SpeakingTopic,
    TestAnswer,
    TestAttempt,
    WritingCheck,
)

logger = logging.getLogger(__name__)

# Восстанавливаются из Таблицы после деплоя: Таблица главнее стартового наполнения из кода.
RESTORED = [Course, Module, SpeakingTopic, NewsPost, SpeakingSession, WritingCheck, TestAttempt, TestAnswer]
# Только копия: уроки правятся в коде (seed_data.py), в приложении редактора для них нет.
EXPORT_ONLY = [Lesson, LessonQuestion]

MODELS = {m.__tablename__: m for m in RESTORED + EXPORT_ONLY}
SHEETS = [m.__tablename__ for m in RESTORED + EXPORT_ONLY]

_CELL_LIMIT = 45000  # предел ячейки Google Таблиц — 50 000 символов
_GUARD = "\u200b"  # чтобы текст ученика не стал формулой


def _encode(value):
    if isinstance(value, datetime):
        return value.isoformat(sep=" ", timespec="seconds")
    if not isinstance(value, str):
        return value
    if len(value) > _CELL_LIMIT:
        packed = "gz:" + base64.b64encode(gzip.compress(value.encode())).decode()
        if len(packed) > 50000:
            logger.error("Sheets mirror: value of %s chars truncated", len(value))
            return value[:_CELL_LIMIT]
        return packed
    if value.startswith(("=", "+", "'", "gz:", _GUARD)):
        return _GUARD + value
    return value


def _decode(column, value):
    kind = column.type.python_type
    if value is None or value == "":
        if column.nullable:
            return None
        if kind is str:
            return ""
        raise ValueError(f"empty {column.name}")
    if kind is bool:
        return str(value).lower() in ("true", "1")
    if kind is int:
        return int(float(value))
    if kind is float:
        return float(value)
    if kind is datetime:
        return datetime.fromisoformat(value)
    if value.startswith("gz:"):
        return gzip.decompress(base64.b64decode(value[3:])).decode()
    return value.removeprefix(_GUARD)


async def rows_for(session: AsyncSession, sheet: str, ids: list[int]) -> list[dict]:
    model = MODELS[sheet]
    found = {o.id: o for o in (await session.execute(select(model).where(model.id.in_(ids)))).scalars()}
    rows = []
    for row_id in ids:
        obj = found.get(row_id)
        if obj is None:
            rows.append({"key": str(row_id), "deleted": "1"})
            continue
        row = {c.name: _encode(getattr(obj, c.name)) for c in model.__table__.columns}
        rows.append({"key": str(row_id), **row, "deleted": ""})
    return rows


async def restore(session: AsyncSession, data: dict) -> list[tuple[str, int]]:
    """Накатывает Таблицу на свежую базу. Возвращает записи, которых в Таблице ещё нет."""
    missing: list[tuple[str, int]] = []
    for model in RESTORED + EXPORT_ONLY:
        sheet = model.__tablename__
        known: set[int] = set()
        for r in data.get(sheet) or []:
            try:
                row_id = int(r["key"])
                known.add(row_id)
                if model in EXPORT_ONLY:
                    continue
                if r.get("deleted"):
                    await session.execute(delete(model).where(model.id == row_id))
                    continue
                values = {c.name: _decode(c, r.get(c.name)) for c in model.__table__.columns if c.name in r}
                await session.merge(model(**values))
            except Exception:
                logger.exception("Sheets restore: bad row in %s: key=%s", sheet, r.get("key"))
        await session.flush()
        ids = (await session.execute(select(model.id))).scalars().all()
        missing += [(sheet, i) for i in ids if i not in known]
    return missing
