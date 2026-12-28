import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

BOT_TOKEN = os.environ.get("BOT_TOKEN", "")
# Только для локальной разработки: не запускать поллинг бота в этом процессе,
# чтобы не конфликтовать с уже поллящим прод-инстансом на Render (тот же токен —
# Telegram разрешает только один активный getUpdates на бота). BOT_TOKEN при этом
# остаётся настоящим, так как он же нужен для проверки подписи initData.
DISABLE_BOT_POLLING = os.environ.get("DISABLE_BOT_POLLING", "") == "1"
WEBAPP_URL = os.environ.get("WEBAPP_URL", "")
# Только для локальной разработки в обычном браузере (без Telegram): запросы без initData
# считаются от этого пользователя. На проде НЕ задавать — иначе любой аноним станет этим юзером.
DEV_USER_ID = int(os.environ.get("DEV_USER_ID", "0"))
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite")
DATABASE_URL = os.environ.get("DATABASE_URL", f"sqlite+aiosqlite:///{BASE_DIR}/assel_ielts.db")
# Админы по Telegram username через запятую (без @, регистр не важен): админка, /news и
# уведомления о заявках на оплату.
ADMIN_USERNAMES = {u.strip().lstrip("@").lower() for u in os.environ.get("ADMIN_USERNAMES", "assel_result,isnrus").split(",") if u.strip()}
WEBAPP_DIR = BASE_DIR / "webapp"
UPLOADS_DIR = BASE_DIR / "uploads"

# Озвучка реплик ИИ-экзаменатора Speaking Practice (backend/services/tts.py). Без ключа
# фронтенд озвучивает встроенным в телефон голосом.
DEEPGRAM_API_KEY = os.environ.get("DEEPGRAM_API_KEY", "")
DEEPGRAM_TTS_MODEL = os.environ.get("DEEPGRAM_TTS_MODEL", "aura-2-pandora-en")  # британский женский голос

# Writing Checker (backend/routers/writing.py): сколько эссе один ученик может проверить за сутки —
# защищает бесплатную квоту Gemini от одного слишком активного пользователя.
WRITING_DAILY_LIMIT = int(os.environ.get("WRITING_DAILY_LIMIT", "20"))
# Модель для Writing Checker отдельно от Speaking: длинный разбор эссе на русском/казахском
# заметно грамотнее у моделей мощнее flash-lite, а скорость тут важна меньше, чем в диалоге.
WRITING_GEMINI_MODEL = os.environ.get("WRITING_GEMINI_MODEL", "gemini-3.5-flash")
# Grammar Checker (backend/routers/grammar.py): проверок в сутки на ученика; считается в памяти процесса.
GRAMMAR_DAILY_LIMIT = int(os.environ.get("GRAMMAR_DAILY_LIMIT", "40"))

# Google Таблица как постоянная копия учеников, покупок, платежей и прогресса (backend/services/sheets.py):
# URL веб-приложения Apps Script (sheets/apps_script.gs) и пароль, вписанный в SECRET этого скрипта.
SHEETS_WEBHOOK_URL = os.environ.get("SHEETS_WEBHOOK_URL", "")
SHEETS_SECRET = os.environ.get("SHEETS_SECRET", "")
SHEETS_ENABLED = bool(SHEETS_WEBHOOK_URL and SHEETS_SECRET)
