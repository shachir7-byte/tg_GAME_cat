import os
from dotenv import load_dotenv

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN", "")
DATABASE_URL = os.getenv("DATABASE_URL", "sqlite+aiosqlite:///kotograd.db")

if not BOT_TOKEN:
    raise RuntimeError("BOT_TOKEN not set in .env")
