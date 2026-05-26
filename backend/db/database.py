import os
import asyncpg

_pool: asyncpg.Pool | None = None

DATABASE_URL = os.environ["DATABASE_URL"]  # set in Render env vars


async def get_pool() -> asyncpg.Pool:
    global _pool
    if _pool is None:
        _pool = await asyncpg.create_pool(DATABASE_URL, min_size=1, max_size=5)
    return _pool


async def get_db():
    """Returns pool (used as async context manager in trip_store)."""
    return await get_pool()


async def init_db() -> None:
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS trips (
                id                   TEXT PRIMARY KEY,
                user_id              TEXT NOT NULL,
                city                 TEXT NOT NULL,
                country              TEXT NOT NULL,
                date_from            TEXT NOT NULL,
                date_to              TEXT NOT NULL,
                traveler_type        TEXT NOT NULL,
                family_members       INTEGER DEFAULT 0,
                known_allergies      TEXT DEFAULT '[]',
                transit_waypoints    TEXT DEFAULT '[]',
                weather_json         TEXT,
                daily_budget         REAL DEFAULT 3000.0,
                currency             TEXT DEFAULT 'INR',
                budget_tier          TEXT DEFAULT 'mid_range',
                budget_json          TEXT,
                travel_style         TEXT DEFAULT 'general',
                group_size           INTEGER DEFAULT 1,
                dietary_restrictions TEXT DEFAULT '[]',
                cuisine_preferences  TEXT DEFAULT 'all',
                known_sensitivities  TEXT DEFAULT '[]',
                native_language      TEXT DEFAULT 'English',
                phrases_needed       TEXT DEFAULT '[]',
                created_at           TEXT DEFAULT (to_char(now(), 'YYYY-MM-DD HH24:MI:SS')),
                expires_at           TEXT NOT NULL
            )
        """)
        await conn.execute("CREATE INDEX IF NOT EXISTS idx_trips_user_id ON trips(user_id)")
        await conn.execute("CREATE INDEX IF NOT EXISTS idx_trips_expires_at ON trips(expires_at)")