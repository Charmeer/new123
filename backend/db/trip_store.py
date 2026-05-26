import json
from datetime import date, timedelta
from typing import Optional

from db.database import get_pool


# ─────────────────────────────────────────────────────────────────────────────
# Internal helpers
# ─────────────────────────────────────────────────────────────────────────────

def _trip_id(user_id: str, city: str, date_from: str, date_to: str) -> str:
    """Deterministic, human-readable trip ID."""
    return f"{user_id}:{city.lower()}:{date_from}:{date_to}"


def _parse_trip_row(row) -> dict:
    """
    Convert an asyncpg Record to a clean Python dict.
    Deserialises all JSON columns. Returns None-safe values.
    """
    trip = dict(row)
    trip["trip_id"] = trip.get("id")
    trip["known_allergies"]      = json.loads(trip.get("known_allergies")      or "[]")
    trip["transit_waypoints"]    = json.loads(trip.get("transit_waypoints")    or "[]")
    trip["dietary_restrictions"] = json.loads(trip.get("dietary_restrictions") or "[]")
    trip["known_sensitivities"]  = json.loads(trip.get("known_sensitivities")  or "[]")
    trip["group_size"]           = trip.get("group_size") or 1
    trip["travel_style"]         = trip.get("travel_style") or "general"
    trip["cuisine_preferences"]  = trip.get("cuisine_preferences") or "all"
    trip["native_language"]      = trip.get("native_language") or "English"
    trip["phrases_needed"]       = json.loads(trip.get("phrases_needed") or "[]")

    for col in ("weather_json", "budget_json"):
        raw = trip.get(col)
        trip[col] = json.loads(raw) if raw else None

    return trip


# ─────────────────────────────────────────────────────────────────────────────
# Trip lifecycle
# ─────────────────────────────────────────────────────────────────────────────

async def create_trip(
    user_id: str,
    city: str,
    country: str,
    date_from: str,
    date_to: str,
    traveler_type: str,
    family_members: int,
    known_allergies: list,
    transit_waypoints: list,
    daily_budget: float = 3000.0,
    currency: str = "INR",
    budget_tier: str = "mid_range",
    travel_style: str = "general",
    group_size: int = 1,
    dietary_restrictions: list = None,
    cuisine_preferences: str = "all",
    known_sensitivities: list = None,
    native_language: str = "English",
    phrases_needed: list = None,
) -> str:
    """
    Insert or replace a trip row.
    expires_at = date_to + 1 day (trip data is considered stale after return).
    Returns trip_id.
    """
    trip_id    = _trip_id(user_id, city, date_from, date_to)
    expires_at = (date.fromisoformat(date_to) + timedelta(days=1)).isoformat()

    if dietary_restrictions is None:
        dietary_restrictions = []
    if known_sensitivities is None:
        known_sensitivities = []
    if phrases_needed is None:
        phrases_needed = []

    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            """
            INSERT INTO trips (
                id, user_id, city, country,
                date_from, date_to, traveler_type,
                family_members, known_allergies, transit_waypoints,
                daily_budget, currency, budget_tier,
                travel_style, group_size,
                dietary_restrictions, cuisine_preferences,
                known_sensitivities, native_language,
                phrases_needed, expires_at
            ) VALUES (
                $1, $2, $3, $4, $5, $6, $7, $8, $9, $10,
                $11, $12, $13, $14, $15, $16, $17, $18, $19, $20, $21
            )
            ON CONFLICT (id) DO UPDATE SET
                user_id              = EXCLUDED.user_id,
                city                 = EXCLUDED.city,
                country              = EXCLUDED.country,
                date_from            = EXCLUDED.date_from,
                date_to              = EXCLUDED.date_to,
                traveler_type        = EXCLUDED.traveler_type,
                family_members       = EXCLUDED.family_members,
                known_allergies      = EXCLUDED.known_allergies,
                transit_waypoints    = EXCLUDED.transit_waypoints,
                daily_budget         = EXCLUDED.daily_budget,
                currency             = EXCLUDED.currency,
                budget_tier          = EXCLUDED.budget_tier,
                travel_style         = EXCLUDED.travel_style,
                group_size           = EXCLUDED.group_size,
                dietary_restrictions = EXCLUDED.dietary_restrictions,
                cuisine_preferences  = EXCLUDED.cuisine_preferences,
                known_sensitivities  = EXCLUDED.known_sensitivities,
                native_language      = EXCLUDED.native_language,
                phrases_needed       = EXCLUDED.phrases_needed,
                expires_at           = EXCLUDED.expires_at
            """,
            trip_id, user_id, city, country,
            date_from, date_to, traveler_type,
            family_members,
            json.dumps(known_allergies),
            json.dumps(transit_waypoints),
            daily_budget, currency, budget_tier,
            travel_style, group_size,
            json.dumps(dietary_restrictions), cuisine_preferences,
            json.dumps(known_sensitivities), native_language,
            json.dumps(phrases_needed),
            expires_at,
        )

    return trip_id


async def get_trip(trip_id: str) -> Optional[dict]:
    """Return full parsed trip row, or None if not found."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT * FROM trips WHERE id = $1", trip_id
        )
    return _parse_trip_row(row) if row else None


async def list_user_trips(user_id: str) -> list[dict]:
    """All trips for a user, newest first."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            "SELECT * FROM trips WHERE user_id = $1 ORDER BY created_at DESC",
            user_id,
        )
    return [_parse_trip_row(r) for r in rows]


# ─────────────────────────────────────────────────────────────────────────────
# Weather persistence
# ─────────────────────────────────────────────────────────────────────────────

async def save_weather(trip_id: str, weather: dict) -> None:
    """Persist weather agent output for a trip."""
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            "UPDATE trips SET weather_json = $1 WHERE id = $2",
            json.dumps(weather), trip_id,
        )


async def get_weather(trip_id: str) -> Optional[dict]:
    """
    Return stored weather dict if present and trip has not expired.
    Returns None if: trip missing, trip expired, or weather never saved.
    """
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT weather_json, expires_at FROM trips WHERE id = $1", trip_id
        )

    if row is None:
        return None
    if row["expires_at"] <= date.today().isoformat():
        return None
    if row["weather_json"] is None:
        return None

    return json.loads(row["weather_json"])


# ─────────────────────────────────────────────────────────────────────────────
# Budget persistence
# ─────────────────────────────────────────────────────────────────────────────

async def save_budget(trip_id: str, budget: dict) -> None:
    """
    Persist budget agent output for a trip.
    Called by /session/{trip_id}/budget after run_budget_agent() completes.
    """
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            "UPDATE trips SET budget_json = $1 WHERE id = $2",
            json.dumps(budget), trip_id,
        )


async def get_budget(trip_id: str) -> Optional[dict]:
    """
    Return stored budget dict, or None if budget agent has not run yet.
    """
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow(
            "SELECT budget_json, expires_at FROM trips WHERE id = $1", trip_id
        )

    if row is None:
        return None
    if row["expires_at"] <= date.today().isoformat():
        return None
    if row["budget_json"] is None:
        return None

    return json.loads(row["budget_json"])