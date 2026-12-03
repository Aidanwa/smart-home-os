"""Agent tools for the user's own calendar (/api/calendar; docs/calendar.md). Offered only to people
who have calendar on and turned on calendar access for the assistant (Settings → Agent:
agent_settings.calendar_access). The gateway checks the same on every call.

Times are local to the home ("YYYY-MM-DD" or "YYYY-MM-DDTHH:MM"). What these return goes to OpenAI
with the conversation: keep it to what the question needs.
"""
import logging
from urllib.parse import quote

from tools.gateway_api import GatewayClient

logger = logging.getLogger(__name__)

MAX_LISTED = 60
MAX_NOTES = 500


class CalendarTools:
    def __init__(self, gw: GatewayClient):
        self.gw = gw

    async def _call(self, user_id, method: str, path: str, **kw):
        return await self.gw.client.request(method, path, cookies=self.gw._mint_user_context_cookie(user_id), **kw)

    @staticmethod
    def _error(res) -> dict:
        try:
            detail = res.json().get("detail")
        except Exception:
            detail = None
        return {"status": "error", "message": detail if isinstance(detail, str) else f"HTTP {res.status_code}"}

    @staticmethod
    def _given(**fields) -> dict:
        return {k: v for k, v in fields.items() if v is not None}

    async def cal_list(self, user_id: str, start: str | None = None, end: str | None = None,
                       calendar: str | None = None, query: str | None = None, **kwargs):
        """Tool: events (occurrences of repeating ones) between start and end."""
        res = await self._call(user_id, "GET", "/api/calendar/events",
                               params=self._given(start=start, end=end, calendar=calendar, q=query))
        if res.status_code != 200:
            return self._error(res)
        data = res.json()
        found = data.get("events", [])
        for e in found:
            if len(e.get("notes", "")) > MAX_NOTES:
                e["notes"] = e["notes"][:MAX_NOTES] + "…"
        out = {"status": "success", "time_zone": data.get("time_zone"), "from": data.get("from"),
               "to": data.get("to"), "events": found[:MAX_LISTED]}
        if len(found) > MAX_LISTED:
            out["more"] = f"{len(found) - MAX_LISTED} more; ask for a shorter range."
        return out

    async def cal_add(self, user_id: str, title: str, start: str, end: str | None = None, all_day: bool = False,
                      calendar: str | None = None, repeat: str | None = None, location: str | None = None,
                      notes: str | None = None, alert_min: int | None = None, **kwargs):
        """Tool: add an event."""
        body = self._given(title=title, start=start, end=end, calendar=calendar, repeat=repeat,
                           location=location, notes=notes)
        body["all_day"] = bool(all_day)
        if alert_min is not None and alert_min >= 0:
            body["alerts"] = [alert_min]
        res = await self._call(user_id, "POST", "/api/calendar/events", json=body)
        if res.status_code != 200:
            return self._error(res)
        return {"status": "success", "added": res.json()}

    async def cal_update(self, user_id: str, id: str, occurrence: str | None = None, title: str | None = None,
                         start: str | None = None, end: str | None = None, all_day: bool | None = None,
                         calendar: str | None = None, repeat: str | None = None, location: str | None = None,
                         notes: str | None = None, alert_min: int | None = None, **kwargs):
        """Tool: change an event, or one occurrence of a repeating one."""
        body = self._given(occurrence=occurrence, title=title, start=start, end=end, all_day=all_day,
                           calendar=calendar, repeat=repeat, location=location, notes=notes)
        if alert_min is not None:
            body["alerts"] = [] if alert_min < 0 else [alert_min]
        if not body or list(body) == ["occurrence"]:
            return {"status": "error", "message": "Nothing to change."}
        res = await self._call(user_id, "PATCH", f"/api/calendar/events/{quote(id, safe='')}", json=body)
        if res.status_code != 200:
            return self._error(res)
        return {"status": "success", "updated": res.json()}

    async def cal_delete(self, user_id: str, id: str, occurrence: str | None = None, scope: str | None = None, **kwargs):
        """Tool: delete an event, or one occurrence of a repeating one."""
        res = await self._call(user_id, "DELETE", f"/api/calendar/events/{quote(id, safe='')}",
                               params=self._given(occurrence=occurrence, scope=scope or "all"))
        if res.status_code != 200:
            return self._error(res)
        return {"status": "success", **res.json()}

    async def cal_birthday(self, user_id: str, name: str, date: str, year: int | None = None,
                           notes: str | None = None, **kwargs):
        """Tool: add or update someone's birthday (found by name)."""
        md = date.strip()[-5:]
        res = await self._call(user_id, "PUT", "/api/calendar/birthdays",
                               json=self._given(name=name, birthday=f"{year}-{md}" if year else md, notes=notes))
        if res.status_code != 200:
            return self._error(res)
        return {"status": "success", **res.json()}
