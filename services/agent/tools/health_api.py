"""Agent tools for the user's own health numbers (/api/health). Offered only to people who have
health on and turned on health access for the assistant (Settings → Agent: agent_settings.health_access).
The gateway checks the same settings on every call, so a tool offered by mistake still can't read
anything. The journal and photos are never available to the assistant, and workout notes are left out.

What these return goes to OpenAI with the conversation: keep it to what the question needs.
"""
import json
import logging
from datetime import datetime, timedelta, timezone

from tools.gateway_api import GatewayClient

logger = logging.getLogger(__name__)

LB = 0.45359237
DISTANCE = {"m": 1.0, "km": 1000.0, "mi": 1609.344}

# health/muscles.py in the gateway (keep in sync): parents, with their heads in brackets.
MUSCLE_KEYS = (
    "pec_major (pec_clavicular, pec_sternal), serratus_anterior, deltoid (delt_front, delt_side, delt_rear), rotator_cuff, "
    "lats, teres_major, rhomboids, trapezius (traps_upper, traps_mid, traps_lower), biceps_brachii (biceps_long, "
    "biceps_short), brachialis, triceps_brachii (triceps_long, triceps_lateral, triceps_medial), brachioradialis, "
    "wrist_flexors, wrist_extensors, erector_spinae, rectus_abdominis, obliques, transverse_abdominis, glute_max, "
    "glute_med, hip_flexors, adductors, quadriceps (rectus_femoris, vastus_lateralis, vastus_medialis, "
    "vastus_intermedius), hamstrings (biceps_femoris, semitendinosus, semimembranosus), gastrocnemius, soleus, "
    "tibialis_anterior"
)

WORKOUT_FORMAT = (
    'JSON object: {"when": ISO-8601 with offset or null (now), "notes": str or null, "exercises": [...]}. '
    'Strength: {"name": "Flat bench barbell press", "sets": 3, "reps": 10, "weight": 135 or null, "unit": "lb"|"kg", '
    '"effort": 1-10 or null}. Cardio: {"name": "Run", "distance": 3.1, "distance_unit": "mi"|"km"|"m", '
    '"minutes": 28, "effort": 6}. Sport or activity (pickleball, tennis, hiking, yoga...): {"name": "Pickleball", '
    '"minutes": 90, "effort": 7}; minutes required, ask if unknown; a score or result goes in notes. "when" is when it '
    'started; if null and minutes are given, it ended now. Use names from the user\'s exercise list; for one that '
    'isn\'t there add "kind": "strength"|"cardio"|"sport" and, for strength, "category": "push"|"pull"|"legs"|"core"|"full_body", '
    '"main" and "helps": lists of the muscles it mainly works and those that assist, as keys from: ' + MUSCLE_KEYS + '. A '
    'muscle with heads in brackets means all of them; name a head only when the lift favours it.'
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

    async def health_get(self, user_id: str, days: int | None = None, muscles: bool | None = None, **kwargs):
        """Tool: an overview of the last N days (default 7), or with muscles the sets per muscle group."""
        days = max(1, min(days or 7, 90))
        if muscles:
            return await self._muscles(user_id, days)
        res = await self._call(user_id, "GET", "/api/health/summary", params={"days": days})
        if res.status_code != 200:
            return self._error(res)
        return {"status": "success", "show_user_in": await self._units(user_id), **res.json()}

    async def _muscles(self, user_id, days: int) -> dict:
        """The Muscles page, trimmed to what a question needs: per group, sets a week against the
        target band, and which muscles/heads and exercises the sets came from."""
        res = await self._call(user_id, "GET", "/api/health/muscles", params={"days": days})
        if res.status_code != 200:
            return self._error(res)
        r = res.json()
        groups = []
        for g in r["groups"]:
            t = g["target"]
            row = {"group": g["name"], "sets_per_week": g["per_week"], "status": g["status"],
                   "target": "ignored" if t.get("ignored") else f"{t['min']:g}-{t['max']:g}",
                   "days_since": g["days_since"], "times_per_week": g["times_per_week"]}
            if g["easy_sets"]:
                row["easy_sets"] = g["easy_sets"]
            if g["could_help"]:
                row["could_help"] = [e["name"] for e in g["could_help"]]
            parts = {}
            for m in g["muscles"]:
                if m["heads"]:
                    parts.update({h["name"]: h["per_week"] for h in m["heads"] if h["per_week"]})
                elif m["per_week"]:
                    parts[m["name"]] = m["per_week"]
            if parts:
                row["by_muscle"] = parts
            if g["exercises"]:
                row["from"] = {e["name"]: e["sets"] for e in g["exercises"][:3]}
            groups.append(row)
        ratios = [{"pair": x["name"], x["a"]["name"]: x["a"]["per_week"], x["b"]["name"]: x["b"]["per_week"],
                   "status": {"a_heavy": f"too much {x['a']['name']}", "b_heavy": f"too much {x['b']['name']}"}
                   .get(x["status"], x["status"])} for x in r["ratios"]]
        return {"status": "success", "from": r["from"], "to": r["to"], "workout_days": r["sessions"],
                "strength_sets": r["strength_sets"], "cardio_and_sport_minutes": r["active_minutes"],
                **({"logged_without_muscles": [e["name"] for e in r["unset"]]} if r["unset"] else {}),
                "note": "Sets per week averaged over the range. A logged set counts 1 for each main muscle and 0.5 "
                        "for each helper; a group counts each set once. status: under/ok/over the user's target "
                        "band. Pairs are flagged past 1.5:1 (too_little = under 4 sets a week, can't judge). "
                        "Cardio and sports aren't counted as sets. by_muscle is per head/part; from = exercise: sets "
                        "in the whole range. easy_sets: sets of exercises logged at effort 5 or below, counted half. "
                        "times_per_week: days a week the group got at least a set. could_help: the user's own exercises "
                        "for a group that's under. logged_without_muscles: exercises that don't count until the user "
                        "sets their muscles (Workouts > Exercises).",
                "groups": groups, "balance": ratios}

    async def health_log(self, user_id: str, entries: list | None = None, **kwargs):
        """Tool: record readings (a coffee, a drink, creatine, protein, a check-in, a weight, screen time, sleep) or a rest day."""
        samples, rest_day = [], False
        for e in entries or []:
            if e.get("metric") == "rest_day":  # not a reading: its own route, and only for today
                rest_day = True
                continue
            s = {"metric": e.get("metric"), "value": e.get("value")}
            if e.get("label"):
                s["label"] = e["label"]
            if e.get("metric") == "sleep":  # a span: time is when they woke (default now)
                try:
                    end = datetime.fromisoformat(e["time"]) if e.get("time") else datetime.now(timezone.utc)
                    assert end.tzinfo is not None
                    s["start"] = (end - timedelta(minutes=float(e.get("value") or 0))).isoformat()
                    s["end"] = end.isoformat()
                except (AssertionError, TypeError, ValueError):
                    return {"status": "error", "message": "sleep needs minutes as value and time as an ISO 8601 time with offset."}
            elif e.get("time"):
                s["start"] = e["time"]
            samples.append(s)
        if rest_day:
            res = await self._call(user_id, "PUT", "/api/health/rest-day")
            if res.status_code != 200:
                return self._error(res)
        if not samples:
            return {"status": "success", "rest_day": True} if rest_day else {"status": "error", "message": "Nothing to record."}
        res = await self._call(user_id, "POST", "/api/health/samples", json={"samples": samples})
        if res.status_code != 200:
            return self._error(res)
        return {"status": "success", "saved": len(samples), **({"rest_day": True} if rest_day else {})}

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
                    entry["new_primary"] = [str(m) for m in x.get("main") or []]
                    entry["new_secondary"] = [str(m) for m in x.get("helps") or []]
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
        minutes = sum(e.get("duration_s") or 0 for e in entries) / 60
        try:
            start = datetime.fromisoformat(data["when"]) if data.get("when") else None
            assert start is None or start.tzinfo is not None
        except (AssertionError, TypeError, ValueError):
            return {"status": "error", "message": "when must be ISO 8601 with an offset, or null."}
        if minutes and start is None:  # logged afterwards: it ended now
            end = datetime.now(timezone.utc)
            start = end - timedelta(minutes=minutes)
        elif minutes:
            end = min(start + timedelta(minutes=minutes), datetime.now(timezone.utc))
        if start is not None:
            body["started_at"] = start.isoformat()
            if minutes and end > start:
                body["ended_at"] = end.isoformat()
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

    async def _find_exercise(self, user_id, name: str) -> tuple[dict | None, dict | None]:
        """(the one exercise matching name, None) or (None, an error listing the candidates)."""
        res = await self._call(user_id, "GET", "/api/health/exercises", params={"include_hidden": "true"})
        if res.status_code != 200:
            return None, self._error(res)
        mine = res.json()
        q = " ".join((name or "").lower().split())
        found = [e for e in mine if e["name"].lower() == q]
        if not found:
            words = q.split()
            found = [e for e in mine if words and all(w in e["name"].lower() for w in words)]
        if len(found) != 1:
            names = [e["name"] for e in (found or [e for e in mine if not e["hidden"]])]
            return None, {"status": "error", "message": "Several exercises match; which one?" if found else "No exercise by that name.",
                          "exercises": names}
        return found[0], None

    async def health_exercise_save(self, user_id: str, exercise: str | None = None, name: str | None = None,
                                   kind: str | None = None, category: str | None = None, equipment: str | None = None,
                                   main: list | None = None, helps: list | None = None, **kwargs):
        """Tool: add an exercise to the user's list (exercise null) or change one (only the fields given)."""
        if exercise:
            ex, err = await self._find_exercise(user_id, exercise)
            if err:
                return err
            body = {k: ex[k] for k in ("name", "kind", "category", "equipment", "primary_muscles", "secondary_muscles", "hidden")}
        else:
            if not name or not kind:
                return {"status": "error", "message": "A new exercise needs a name and a kind."}
            body = {"name": name, "kind": kind, "category": None, "equipment": None, "primary_muscles": [], "secondary_muscles": []}
        for k, v in (("name", name), ("kind", kind), ("category", category), ("equipment", equipment),
                     ("primary_muscles", main), ("secondary_muscles", helps)):
            if v is not None:
                body[k] = [str(m) for m in v] if isinstance(v, list) else v
        if body["kind"] != "strength":
            body["category"] = body["kind"]
            body["primary_muscles"], body["secondary_muscles"] = [], []
        elif body["category"] in (None, "cardio", "sport"):
            return {"status": "error", "message": "A strength exercise needs a category: push, pull, legs, core or full_body."}
        body["secondary_muscles"] = [m for m in body["secondary_muscles"] if m not in body["primary_muscles"]]
        res = await (self._call(user_id, "PUT", f"/api/health/exercises/{ex['id']}", json=body) if exercise
                     else self._call(user_id, "POST", "/api/health/exercises", json=body))
        if res.status_code not in (200, 201):
            return self._error(res)
        out = res.json()
        return {"status": "success", "saved": "changed" if exercise else "added", "exercise": out["name"],
                "kind": out["kind"], "category": out["category"], "equipment": out["equipment"],
                "main": out["primary_muscles"], "helps": out["secondary_muscles"]}

    async def health_exercise(self, user_id: str, name: str, sessions: int | None = None, **kwargs):
        """Tool: one exercise's recent sessions and the user's records for it."""
        ex, err = await self._find_exercise(user_id, name)
        if err:
            return err
        res = await self._call(user_id, "GET", f"/api/health/exercises/{ex['id']}/history",
                               params={"limit": max(1, min(sessions or 10, 50))})
        if res.status_code != 200:
            return self._error(res)
        hist = res.json()
        out = []
        for h in hist:
            row = {"date": h["date"], **{k: v for k, v in h["stats"].items() if v is not None}}
            work = []  # warm-ups aren't in the stats either; a set's drops follow it in the same list
            for s in h["sets"]:
                if s.get("warmup"):
                    continue
                if s.get("drop") and work:
                    work[-1].append([s["reps"], s["weight_kg"]])
                else:
                    work.append([[s["reps"], s["weight_kg"]]])
            if work:
                row["sets_reps_kg"] = [x[0] if len(x) == 1 else x for x in work]
            if h.get("effort") is not None:
                row["effort"] = h["effort"]
            out.append(row)

        def best(key, low=False):
            have = [r for r in out if r.get(key)]
            if not have:
                return None
            r = (min if low else max)(have, key=lambda r: r[key])
            return {"value": r[key], "date": r["date"]}

        keys = (["pace_s_per_km", "distance_m"] if ex["kind"] == "cardio" else ["duration_s"] if ex["kind"] == "sport"
                else ["e1rm_kg", "top_weight_kg", "volume_kg", "best_set_reps"])
        records = {k: b for k in keys if (b := best(k, low=k == "pace_s_per_km"))}
        worked = {k: v for k, v in (("main", ex.get("primary_muscles")), ("helps", ex.get("secondary_muscles"))) if v}
        return {"status": "success", "exercise": ex["name"], "kind": ex["kind"],
                **({"muscles": worked} if worked else {}),
                "note": "kg, m and s/km; e1rm is an Epley estimate. Records are within these sessions only.",
                "show_user_in": await self._units(user_id), "sessions_newest_first": out, "records": records}
