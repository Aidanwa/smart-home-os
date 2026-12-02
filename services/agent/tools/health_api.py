"""Agent tools for the user's own health numbers (/api/health). Offered only to people who have
health on and turned on health access for the assistant (Settings → Agent: agent_settings.health_access).
The gateway checks the same settings on every call, so a tool offered by mistake still can't read
anything. The journal and photos are never available to the assistant, and workout notes are left out.

What these return goes to OpenAI with the conversation: keep it to what the question needs.
"""
import json
import logging

from tools.gateway_api import GatewayClient

logger = logging.getLogger(__name__)

LB = 0.45359237
DISTANCE = {"m": 1.0, "km": 1000.0, "mi": 1609.344}

WORKOUT_FORMAT = (
    'JSON object: {"when": ISO-8601 with offset or null (now), "notes": str or null, "exercises": [...]}. '
    'Strength: {"name": "Flat bench barbell press", "sets": 3, "reps": 10, "weight": 135 or null, "unit": "lb"|"kg", '
    '"effort": 1-10 or null}. Cardio: {"name": "Run", "distance": 3.1, "distance_unit": "mi"|"km"|"m", '
    '"minutes": 28, "effort": 6}. Use names from the user\'s exercise list; for one that isn\'t there add '
    '"kind": "strength"|"cardio" and "category": "push"|"pull"|"legs"|"core"|"full_body"|"cardio".'
)


class HealthTools:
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

    async def health_get(self, user_id: str, days: int | None = None, **kwargs):
        """Tool: an overview of the last N days (default 7)."""
        res = await self._call(user_id, "GET", "/api/health/summary", params={"days": max(1, min(days or 7, 90))})
        if res.status_code != 200:
            return self._error(res)
        return {"status": "success", "show_user_in": await self._units(user_id), **res.json()}

    async def health_log(self, user_id: str, entries: list | None = None, **kwargs):
        """Tool: record readings (a coffee, a drink, a check-in, a weight, screen time)."""
        samples = []
        for e in entries or []:
            s = {"metric": e.get("metric"), "value": e.get("value")}
            if e.get("label"):
                s["label"] = e["label"]
            if e.get("time"):
                s["start"] = e["time"]
            samples.append(s)
        if not samples:
            return {"status": "error", "message": "Nothing to record."}
        res = await self._call(user_id, "POST", "/api/health/samples", json={"samples": samples})
        if res.status_code != 200:
            return self._error(res)
        return {"status": "success", "saved": len(samples)}

    async def health_workout(self, user_id: str, workout: str, **kwargs):
        """Tool: log a workout from JSON (WORKOUT_FORMAT)."""
        try:
            data = json.loads(workout)
            assert isinstance(data, dict) and isinstance(data.get("exercises"), list)
        except Exception:
            return {"status": "error", "message": "workout must be a JSON object with an exercises list. " + WORKOUT_FORMAT}
        entries = []
        try:
            for x in data["exercises"]:
                entry = {"exercise": str(x["name"]), "effort": x.get("effort")}
                if x.get("kind"):
                    entry["new_kind"] = x["kind"]
                    entry["new_category"] = x.get("category")
                if x.get("sets") or x.get("reps"):
                    weight = x.get("weight")
                    if weight is not None and (x.get("unit") or "lb") == "lb":
                        weight = round(float(weight) * LB, 2)
                    entry["scheme"] = {"sets": int(x.get("sets") or 1), "reps": int(x.get("reps") or 0),
                                       "weight_kg": weight}
                if x.get("distance") is not None:
                    entry["distance_m"] = round(float(x["distance"]) * DISTANCE[x.get("distance_unit") or "mi"], 1)
                if x.get("minutes") is not None:
                    entry["duration_s"] = int(round(float(x["minutes"]) * 60))
                entries.append(entry)
        except (KeyError, TypeError, ValueError) as e:
            return {"status": "error", "message": f"Couldn't read an exercise ({type(e).__name__}). " + WORKOUT_FORMAT}
        body = {"entries": entries, "notes": data.get("notes")}
        if data.get("when"):
            body["started_at"] = data["when"]
        res = await self._call(user_id, "POST", "/api/health/workouts", json=body)
        if res.status_code == 422:
            out = self._error(res)
            names = await self._call(user_id, "GET", "/api/health/exercises")
            if names.status_code == 200:
                out["your_exercises"] = [e["name"] for e in names.json()]
            return out
        if res.status_code != 201:
            return self._error(res)
        return {"status": "success", "exercises": len(entries)}

    async def _units(self, user_id) -> dict:
        """The units the user reads weights and distances in (Settings → Account; lb and mi by default)."""
        res = await self._call(user_id, "GET", "/api/platform/preferences")
        ui = (res.json().get("ui_settings") or {}) if res.status_code == 200 else {}
        return {"weight": ui.get("weight_unit") or "lb", "distance": ui.get("distance_unit") or "mi"}

    async def health_exercise(self, user_id: str, name: str, sessions: int | None = None, **kwargs):
        """Tool: one exercise's recent sessions and the user's records for it."""
        res = await self._call(user_id, "GET", "/api/health/exercises", params={"include_hidden": "true"})
        if res.status_code != 200:
            return self._error(res)
        mine = res.json()
        q = " ".join((name or "").lower().split())
        found = [e for e in mine if e["name"].lower() == q]
        if not found:
            words = q.split()
            found = [e for e in mine if words and all(w in e["name"].lower() for w in words)]
        if len(found) != 1:
            names = [e["name"] for e in (found or [e for e in mine if not e["hidden"]])]
            return {"status": "error", "message": "Several exercises match; which one?" if found else "No exercise by that name.",
                    "exercises": names}
        ex = found[0]
        res = await self._call(user_id, "GET", f"/api/health/exercises/{ex['id']}/history",
                               params={"limit": max(1, min(sessions or 10, 50))})
        if res.status_code != 200:
            return self._error(res)
        hist = res.json()
        out = []
        for h in hist:
            row = {"date": h["date"], **{k: v for k, v in h["stats"].items() if v is not None}}
            if h["sets"]:
                row["sets_reps_kg"] = [[s["reps"], s["weight_kg"]] for s in h["sets"]]
            if h.get("effort") is not None:
                row["effort"] = h["effort"]
            out.append(row)

        def best(key, low=False):
            have = [r for r in out if r.get(key)]
            if not have:
                return None
            r = (min if low else max)(have, key=lambda r: r[key])
            return {"value": r[key], "date": r["date"]}

        keys = (["pace_s_per_km", "distance_m"] if ex["kind"] == "cardio"
                else ["e1rm_kg", "top_weight_kg", "volume_kg", "best_set_reps"])
        records = {k: b for k in keys if (b := best(k, low=k == "pace_s_per_km"))}
        return {"status": "success", "exercise": ex["name"], "kind": ex["kind"],
                "note": "kg, m and s/km; e1rm is an Epley estimate. Records are within these sessions only.",
                "show_user_in": await self._units(user_id), "sessions_newest_first": out, "records": records}
