from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from sqlalchemy.orm import declarative_base
from bot.config import DATABASE_URL

engine = create_async_engine(DATABASE_URL, echo=False)
AsyncSessionLocal = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
Base = declarative_base()


async def get_session() -> AsyncSession:
    async with AsyncSessionLocal() as session:
        yield session


async def init_db():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        # Безопасная миграция для существующих SQLite БД
        if engine.dialect.name == "sqlite":
            await conn.execute(text("PRAGMA journal_mode=WAL"))
            await conn.execute(text("PRAGMA synchronous=NORMAL"))
            cols_res = await conn.execute(text("PRAGMA table_info(players)"))
            col_names = {row[1] for row in cols_res.fetchall()}
            if "state_json" not in col_names:
                await conn.execute(text("ALTER TABLE players ADD COLUMN state_json JSON"))
            if "nickname_lower" not in col_names:
                await conn.execute(text("ALTER TABLE players ADD COLUMN nickname_lower VARCHAR(100)"))
                await conn.execute(
                    text("UPDATE players SET nickname_lower = LOWER(nickname) WHERE nickname IS NOT NULL AND nickname_lower IS NULL")
                )
            await conn.execute(
                text("CREATE UNIQUE INDEX IF NOT EXISTS ix_players_nickname_lower ON players (nickname_lower)")
            )
            promo_cols_res = await conn.execute(text("PRAGMA table_info(promocodes)"))
            promo_cols = {row[1] for row in promo_cols_res.fetchall()}
            if "extra_rewards" not in promo_cols:
                await conn.execute(text("ALTER TABLE promocodes ADD COLUMN extra_rewards JSON"))
