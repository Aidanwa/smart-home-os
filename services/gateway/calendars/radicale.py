"""Talking to Radicale, the CalDAV server behind the calendar (radicale/, docs/calendar.md).

Radicale trusts the X-Remote-User header (only the gateway can reach it, on compose's
calendar_net), so every call here acts as one person: Radicale's owner_only rights then keep it
inside that person's folder, /<user id>/.

Never log event text. Paths hold only user ids and event ids."""
import logging
import os

import httpx

logger = logging.getLogger(__name__)

RADICALE_URL = os.environ.get("RADICALE_URL", "http://radicale:5232").rstrip("/")
DAV_PREFIX = "/dav"  # where the gateway serves it (api/dav_routes.py)

_client: httpx.AsyncClient | None = None


def client() -> httpx.AsyncClient:
    global _client
    if _client is None:
        _client = httpx.AsyncClient(base_url=RADICALE_URL, timeout=httpx.Timeout(30.0, connect=5.0))
    return _client


async def close() -> None:
    global _client
    if _client is not None:
        await _client.aclose()
        _client = None


class Unavailable(Exception):
    """Radicale didn't answer, or answered with a server error."""


def principal(user_id: str) -> str:
    return f"/{user_id}/"


async def send(user_id: str, method: str, path: str, *, headers: dict | None = None,
               content: bytes | None = None, host: str | None = None) -> httpx.Response:
    """One request to Radicale as `user_id`. `path` is Radicale's own (without /dav). `host` is
    the Host the phone used, which Radicale compares with a MOVE's Destination."""
    h = dict(headers or {})
    h["X-Remote-User"] = user_id
    h["X-Script-Name"] = DAV_PREFIX
    if host:
        h["Host"] = host
    try:
        return await client().request(method, path, headers=h, content=content)
    except httpx.HTTPError as e:
        raise Unavailable(type(e).__name__) from None


async def provision(user_id: str) -> None:
    """Make sure the person's folder exists. Radicale creates it, with the Personal and Birthdays
    calendars (radicale/config, predefined_collections), on their first request."""
    r = await send(user_id, "PROPFIND", principal(user_id), headers={"Depth": "0"})
    if r.status_code != 207:
        raise Unavailable(f"PROPFIND {r.status_code}")


async def delete_user(user_id: str) -> None:
    """Delete everything the person has in Radicale (their account is being deleted). Best effort:
    on failure, log where the files are so they can be removed by hand."""
    try:
        r = await send(user_id, "DELETE", principal(user_id))
        if r.status_code in (200, 204, 404):
            return
        problem = f"status {r.status_code}"
    except Unavailable as e:
        problem = str(e)
    logger.warning("Calendar files of deleted account %s not removed (%s); delete "
                   "volumes/radicale/collections/collection-root/%s by hand", user_id, problem, user_id)
