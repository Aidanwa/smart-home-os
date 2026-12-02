import httpx
import logging
import uuid
from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from typing import Optional

from core.access import Access, get_access, require_perm
from shared.database.core import get_db
from shared.database.models import Home, HomeResident, User
from .models import HomeUpdate, HomeResponse, ResidentIn

router = APIRouter(prefix="/api/home", tags=["Home Configuration"])
logger = logging.getLogger(__name__)

async def resolve_spatial_data(address: Optional[str], lat: Optional[float], lon: Optional[float]) -> tuple[Optional[float], Optional[float], dict, Optional[str]]:
    """Geocodes an address via OpenStreetMap and fetches the NWS Weather Grid.
    Returns (lat, lon, weather_grid, address); address is Nominatim's display_name when geocoded."""
    weather_grid = {}
    # Keep the caller's address unless geocoding succeeds (previously unbound if skipped/failed)
    new_address = address
    
    # Add follow_redirects=True so httpx handles any 301/302 responses automatically
    async with httpx.AsyncClient(follow_redirects=True) as client:
        # 1. Geocode Address if lat/lon are missing
        if address and (not lat or not lon):
            try:
                headers = {"User-Agent": "SmartHomeOS_Aidanwa/1.0 (https://github.com/aidanwa/smart-home-os)"}
                res = await client.get(
                    "https://nominatim.openstreetmap.org/search",
                    params={"q": address, "format": "json", "limit": 1},
                    headers=headers,
                    timeout=5.0
                )
                res.raise_for_status()
                data = res.json()
                if data:
                    lat = float(data[0]["lat"])
                    lon = float(data[0]["lon"])
                    new_address = data[0].get("display_name", address)
            except Exception as e:
                logger.warning(f"Failed to geocode address: {e}")

        # 2. Resolve Weather Grid if we have coordinates
        if lat and lon:
            try:
                # Format to 4 decimal places ({lat:.4f}) to satisfy the NWS API and avoid redirects
                res = await client.get(f"https://api.weather.gov/points/{lat:.4f},{lon:.4f}", timeout=5.0)
                res.raise_for_status()
                props = res.json().get("properties", {})
                weather_grid = {
                    "gridId": props.get("gridId"),
                    "gridX": props.get("gridX"),
                    "gridY": props.get("gridY"),
                    "timezone": props.get("timeZone", "UTC") 
                }
            except Exception as e:
                logger.warning(f"Failed to fetch NWS grid: {e}")

    return lat, lon, weather_grid, new_address


async def _load_home(session: AsyncSession) -> Home | None:
    # populate_existing: after a save, read the residents back fresh rather than from the session.
    return await session.scalar(select(Home).limit(1).execution_options(populate_existing=True))


async def _home_out(session: AsyncSession, home: Home | None, access: Access) -> dict | None:
    """The home profile for this viewer. A resident's linked account is named only if the viewer
    may see that person (as on the Presence screen); otherwise just `linked`."""
    if home is None:
        return None
    ids = [r.user_id for r in home.residents if r.user_id]
    names = dict((await session.execute(select(User.id, User.username).where(User.id.in_(ids)))).all()) if ids else {}
    out = HomeResponse.model_validate(home, from_attributes=True).model_dump(exclude={"residents"})
    out["residents"] = []
    for r in home.residents:
        visible = r.user_id is not None and access.can_see_person(r.user_id)
        out["residents"].append({
            "id": r.id, "name": r.name, "linked": r.user_id is not None,
            "user_id": r.user_id if visible else None,
            "username": names.get(r.user_id) if visible else None,
        })
    return out


async def _apply_residents(session: AsyncSession, home: Home, incoming: list[ResidentIn], access: Access) -> None:
    """Replace the residents with `incoming`, in order. Someone may link only accounts they can see
    (admins: any), and a link to an account they can't see is kept as it is: its resident can't be
    re-linked or removed by them."""
    existing = {r.id: r for r in home.residents}
    sent = {i.id for i in incoming if i.id}
    for r in existing.values():
        if r.id not in sent and r.user_id and not access.can_see_person(r.user_id):
            raise HTTPException(403, "A resident linked to an account you can't see can only be removed by an admin.")

    wanted: list[uuid.UUID] = []
    for item in incoming:
        current = existing[item.id].user_id if item.id in existing else None
        if current and not access.can_see_person(current):
            wanted.append(current)
            continue
        if item.user_id and item.user_id != current and not access.can_see_person(item.user_id):
            raise HTTPException(403, "You can only link residents to accounts you can see.")
        wanted.append(item.user_id)

    linked = [u for u in wanted if u]
    if len(linked) != len(set(linked)):
        raise HTTPException(422, "Each account can be linked to only one resident.")
    if linked:
        found = set((await session.execute(select(User.id).where(User.id.in_(linked)))).scalars())
        if missing := set(linked) - found:
            raise HTTPException(422, "No such account." if len(missing) == 1 else "Some of those accounts don't exist.")

    # Clear every link first so moving an account between residents can't trip the unique key mid-flush.
    for r in existing.values():
        r.user_id = None
    await session.flush()

    residents = []
    for pos, (item, user_id) in enumerate(zip(incoming, wanted)):
        r = existing.get(item.id) if item.id else None
        if r is None:
            r = HomeResident()
        r.name = item.name.strip()
        r.user_id = user_id
        r.position = pos
        residents.append(r)
    home.residents = residents  # delete-orphan removes the ones left out

@router.get("", response_model=Optional[HomeResponse])
async def get_home(
    session: AsyncSession = Depends(get_db),
    access: Access = Depends(get_access),
):
    """Fetch the singleton home profile. Returns null if not configured."""
    return await _home_out(session, await _load_home(session), access)


@router.get("/accounts")
async def linkable_accounts(
    session: AsyncSession = Depends(get_db),
    access: Access = Depends(require_perm("home")),
):
    """Accounts a resident can be linked to: active ones this user may see (admins: all)."""
    rows = (await session.execute(
        select(User.id, User.username).where(User.is_active == True).order_by(User.username))).all()  # noqa: E712
    return [{"id": uid, "username": name} for uid, name in rows if access.can_see_person(uid)]

@router.post("", response_model=HomeResponse)
async def create_home(
    data: HomeUpdate,
    request: Request,
    session: AsyncSession = Depends(get_db),
    access: Access = Depends(require_perm("home"))
):
    """Initialize the smart home context."""
    existing = await session.scalar(select(Home).limit(1))
    if existing:
        raise HTTPException(status_code=400, detail="Home profile already exists. Use PUT to update.")

    lat, lon, grid, full_address = await resolve_spatial_data(data.address, data.latitude, data.longitude)
    
    new_home = Home(
        nickname=data.nickname,
        address=full_address,
        timezone=grid.get("timezone", data.timezone), # Prioritize NWS timezone if found
        latitude=lat,
        longitude=lon,
        weather_grid=grid,
        bottom_floor=data.bottom_floor,
        top_floor=data.top_floor,
        residents=[],
    )
    session.add(new_home)
    await session.flush()
    if data.residents is not None:
        await _apply_residents(session, new_home, data.residents, access)
    await session.commit()
    await request.app.state.scheduler.reload_all()  # the home timezone may have changed
    return await _home_out(session, await _load_home(session), access)

@router.put("", response_model=HomeResponse)
async def update_home(
    data: HomeUpdate,
    request: Request,
    session: AsyncSession = Depends(get_db),
    access: Access = Depends(require_perm("home"))
):
    """Update the home profile and recalculate grids if address changes."""
    home = await session.scalar(select(Home).limit(1))
    if not home:
        raise HTTPException(status_code=404, detail="Home profile not found.")

    # Default to the incoming data address in case the if-block is skipped
    full_address = data.address

    # Look the address up again only when it changed, explicit coordinates were sent, or the
    # last lookup failed. (The form never sends coordinates, so comparing them to the stored
    # ones made every save, even a nickname change, hit Nominatim and NWS.)
    coords_given = data.latitude is not None and data.longitude is not None
    lookup_failed = bool(home.address) and (home.latitude is None or not home.weather_grid)
    if data.address != home.address or coords_given or lookup_failed:
        lat, lon, grid, full_address = await resolve_spatial_data(data.address, data.latitude, data.longitude)
        home.latitude = lat
        home.longitude = lon
        home.weather_grid = grid
        if grid and grid.get("timezone"):
            home.timezone = grid["timezone"]

    home.nickname = data.nickname
    home.address = full_address
    home.bottom_floor = data.bottom_floor
    home.top_floor = data.top_floor
    
    # Only override timezone manually if the user explicitly set it and NWS didn't overwrite it
    if data.timezone and not (home.weather_grid and home.weather_grid.get("timezone")):
        home.timezone = data.timezone

    if data.residents is not None:
        await _apply_residents(session, home, data.residents, access)

    await session.commit()
    await request.app.state.scheduler.reload_all()  # the home timezone may have changed
    return await _home_out(session, await _load_home(session), access)

@router.delete("", status_code=status.HTTP_204_NO_CONTENT)
async def delete_home(
    request: Request,
    session: AsyncSession = Depends(get_db),
    user = Depends(require_perm("home"))
):
    """Delete the singleton home profile."""
    home = await session.scalar(select(Home).limit(1))
    if not home:
        raise HTTPException(status_code=404, detail="Home profile not found.")
    
    await session.delete(home)
    await session.commit()
    await request.app.state.scheduler.reload_all()  # the home timezone may have changed
    return None