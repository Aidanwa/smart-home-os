"""Agent tools for the user's own to-do list (/api/todos; docs/todos.md). Offered only to people who
turned on to-do access for the assistant (Settings → Agent: agent_settings.todo_access). The gateway
checks the same on every call. API-token chats (Siri) only get todo_add.

What these return goes to OpenAI with the conversation: keep it to what the question needs.
"""
import logging
from urllib.parse import quote

from tools.gateway_api import GatewayClient

logger = logging.getLogger(__name__)

MAX_LISTED = 40
MAX_NOTES = 300
_FIELDS = ("id", "title", "importance", "effort", "due_date", "reasons", "notes")


class TodoTools:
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
    def _brief(item: dict | None) -> dict | None:
        if item is None:
            return None
        out = {k: item.get(k) for k in _FIELDS if item.get(k) not in (None, "", [])}
        if len(out.get("notes", "")) > MAX_NOTES:
            out["notes"] = out["notes"][:MAX_NOTES] + "…"
        return out

    async def todo_list(self, user_id: str, include_done: bool | None = None, **kwargs):
        """Tool: today's frog and the open to-dos, best first."""
        res = await self._call(user_id, "GET", "/api/todos")
        if res.status_code != 200:
            return self._error(res)
        data = res.json()
        frog = data.get("frog")
        items = [self._brief(i) for i in data.get("items", [])]
        out = {"status": "success", "today": data.get("day"),
               "frog": self._brief(frog) | {"done": frog.get("status") == "done"} if frog else None,
               "tomorrow_frog": (data.get("tomorrow_frog") or {}).get("title"),
               "open": items[:MAX_LISTED],
               "delegate_or_drop": [self._brief(i) for i in data.get("later", [])][:MAX_LISTED],
               "frog_streak_days": data.get("streak", 0)}
        if len(items) > MAX_LISTED:
            out["more"] = f"{len(items) - MAX_LISTED} more open"
        if include_done:
            out["done_today"] = [i.get("title") for i in data.get("done_today", [])]
        return out

    async def todo_add(self, user_id: str, title: str, importance: str | None = None, effort: str | None = None,
                       due_date: str | None = None, notes: str | None = None, **kwargs):
        """Tool: add a to-do."""
        body = {k: v for k, v in {"title": title, "importance": importance, "effort": effort,
                                  "due_date": due_date, "notes": notes}.items() if v is not None}
        res = await self._call(user_id, "POST", "/api/todos", json=body)
        if res.status_code != 200:
            return self._error(res)
        added = res.json()
        return {"status": "success", "added": self._brief(added) if "id" in added else title}

    async def todo_done(self, user_id: str, id: str, **kwargs):
        """Tool: tick a to-do off."""
        res = await self._call(user_id, "PATCH", f"/api/todos/{quote(id, safe='')}", json={"status": "done"})
        if res.status_code != 200:
            return self._error(res)
        return {"status": "success", "done": res.json().get("title")}

    async def todo_update(self, user_id: str, id: str, title: str | None = None, importance: str | None = None,
                          effort: str | None = None, due_date: str | None = None, notes: str | None = None,
                          status: str | None = None, frog: str | None = None, **kwargs):
        """Tool: change a to-do, drop or reopen it, or make it today's or tomorrow's frog."""
        body = {k: v for k, v in {"title": title, "importance": importance, "effort": effort, "notes": notes,
                                  "status": status}.items() if v is not None}
        if due_date is not None:
            body["due_date"] = None if due_date.strip().upper() == "NONE" else due_date
        path = f"/api/todos/{quote(id, safe='')}"
        if body:
            res = await self._call(user_id, "PATCH", path, json=body)
            if res.status_code != 200:
                return self._error(res)
        if frog in ("today", "tomorrow"):
            res = await self._call(user_id, "PUT", "/api/todos/frog", json={"id": id, "day": frog})
            if res.status_code != 200:
                return self._error(res)
        elif not body:
            return {"status": "error", "message": "Nothing to change."}
        return {"status": "success", "updated": self._brief(res.json())}
