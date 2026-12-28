"""Приём файлов от учеников."""

from fastapi import HTTPException, UploadFile

MAX_AUDIO_BYTES = 15 * 1024 * 1024  # с запасом на несколько минут ответа


async def read_audio(upload: UploadFile) -> bytes:
    data = await upload.read(MAX_AUDIO_BYTES + 1)
    if len(data) > MAX_AUDIO_BYTES:
        raise HTTPException(status_code=413, detail="Запись слишком длинная — запиши ответ короче.")
    return data
