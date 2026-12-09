"""Everything one person has in Health, as a zip they download (GET /api/health/export).

The zip is streamed as it's made: nothing is written to the SD card, and only one photo is in
memory at a time. The caller reads every row from the database first (the session is closed
before the response streams); photo files are read and decrypted while streaming.

Values are in the stored units (README.txt in the zip says which); times are UTC with the
local date they count towards. Deleted readings (Undo, waiting to be purged) are left out.
"""
import csv
import io
import json
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime

from health import photos as photo_files
from health.crypto import decrypt_text
from health.metrics import METRICS

README = """Your health data from the smart home hub, exported {when} (UTC).

profile.json   Your health settings: height, birth date, goals, drinks, daily tasks, saved workouts.
samples.csv    Every reading: weight and body composition, steps, sleep, caffeine, alcohol, water, creatine,
               protein eaten (protein_intake; "protein" is the scale's %),
               check-ins and the rest. "unit" says what "value" is in.
weighins.csv   The scale's weigh-ins that are yours (weight in kg, impedance in ohms).
exercises.csv  Your exercise list.
workouts.csv   One row per workout.
sets.csv       One row per set (strength) or per exercise (cardio), linked by workout_id; warmup = yes for warm-ups,
               drop = yes for a drop continuing the set above, superset_next = yes when done with the next exercise.
               Weights in kg, distances in metres, times in seconds.
journal/       One text file per day.
photos/        Your progress photos, named by date and angle.

Times are UTC (ISO 8601). local_date is the day a reading counts towards, in the time zone it
was logged in.
"""


@dataclass
class Bundle:
    profile: dict
    samples: list = field(default_factory=list)      # HealthSample rows
    weighins: list = field(default_factory=list)     # HealthScaleReading rows
    exercises: list = field(default_factory=list)    # HealthExercise rows
    workouts: list = field(default_factory=list)     # (HealthWorkout, [(entry, exercise name, kind, [sets])])
    journal: list = field(default_factory=list)      # HealthJournal rows
    photos: list = field(default_factory=list)       # HealthPhoto rows


class _Pipe(io.RawIOBase):
    """A write-only stream that hands out what was written since the last take()."""

    def __init__(self):
        self._buf = bytearray()
        self._pos = 0

    def writable(self):
        return True

    def write(self, b):
        self._buf += b
        self._pos += len(b)
        return len(b)

    def tell(self):
        return self._pos

    def take(self) -> bytes:
        out = bytes(self._buf)
        self._buf.clear()
        return out


def _iso(dt: datetime | None) -> str:
    return dt.isoformat() if dt else ""


def _csv(header: list[str], rows) -> bytes:
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(header)
    w.writerows(rows)
    return out.getvalue().encode("utf-8")


def _files(b: Bundle, now: datetime) -> Iterator[tuple[str, bytes | None, object]]:
    """(name in the zip, bytes, or None with a photo row to read lazily)."""
    yield "README.txt", README.format(when=now.strftime("%Y-%m-%d %H:%M")).encode(), None
    yield "profile.json", json.dumps(b.profile, indent=2, default=str).encode(), None
    yield "samples.csv", _csv(
        ["metric", "value", "unit", "start", "end", "local_date", "label", "source"],
        ([s.metric, s.value, METRICS[s.metric].unit if s.metric in METRICS else "", _iso(s.start_at), _iso(s.end_at),
          s.local_date.isoformat(), s.label or "", s.source] for s in b.samples)), None
    yield "weighins.csv", _csv(
        ["measured_at", "weight_kg", "impedance", "model", "assigned_by"],
        ([_iso(r.measured_at), r.weight_kg, r.impedance or "", r.model or "", r.assigned_by or ""] for r in b.weighins)), None
    yield "exercises.csv", _csv(
        ["name", "kind", "category", "equipment", "primary_muscles", "secondary_muscles", "hidden"],
        ([e.name, e.kind, e.category or "", e.equipment or "", " ".join(e.primary_muscles or []),
          " ".join(e.secondary_muscles or []), e.hidden] for e in b.exercises)), None
    yield "workouts.csv", _csv(
        ["workout_id", "local_date", "started_at", "ended_at", "source", "notes"],
        ([str(w.id), w.local_date.isoformat(), _iso(w.started_at), _iso(w.ended_at), w.source, w.notes or ""]
         for w, _ in b.workouts)), None
    rows = []
    for w, entries in b.workouts:
        for pos, (e, name, kind, sets) in enumerate(entries, 1):
            base = [str(w.id), w.local_date.isoformat(), pos, name, kind]
            tail = [e.effort or "", e.distance_m or "", e.duration_s or "", e.notes or ""]
            link = ["yes" if e.superset_next else "", e.incline_pct if e.incline_pct is not None else ""]
            if sets:
                rows += [base + [i, s.reps if s.reps is not None else "", s.weight_kg if s.weight_kg is not None else "",
                                 s.effort or ""] + tail + ["yes" if s.warmup else "", "yes" if s.is_drop else "", *link]
                         for i, s in enumerate(sets, 1)]
            else:
                rows.append(base + ["", "", "", ""] + tail + ["", "", *link])
    yield "sets.csv", _csv(["workout_id", "local_date", "exercise_number", "exercise", "kind", "set", "reps", "weight_kg",
                            "set_effort", "exercise_effort", "distance_m", "duration_s", "exercise_notes", "warmup", "drop", "superset_next", "incline_pct"], rows), None
    for j in b.journal:
        yield f"journal/{j.local_date.isoformat()}.txt", decrypt_text(j.body_enc).encode("utf-8"), None
    seen: set[str] = set()
    for p in b.photos:
        ext = "png" if p.content_type == "image/png" else "jpg"
        name = f"{p.local_date.isoformat()}_{p.taken_at.strftime('%H%M')}{'_' + p.angle if p.angle else ''}"
        n, stem = 2, name
        while name in seen:
            name, n = f"{stem}_{n}", n + 1
        seen.add(name)
        yield f"photos/{name}.{ext}", None, p


def stream(b: Bundle, now: datetime) -> Iterator[bytes]:
    pipe = _Pipe()
    missing = []
    with zipfile.ZipFile(pipe, "w") as z:
        for name, data, photo in _files(b, now):
            if data is None:
                try:
                    data = photo_files.load(photo.file_name)
                except Exception:  # a missing or unreadable file: say so in the zip, carry on
                    missing.append(name)
                    continue
                z.writestr(zipfile.ZipInfo(name, now.timetuple()[:6]), data, compress_type=zipfile.ZIP_STORED)
            else:
                z.writestr(zipfile.ZipInfo(name, now.timetuple()[:6]), data, compress_type=zipfile.ZIP_DEFLATED)
            yield pipe.take()
        if missing:
            z.writestr("photos/MISSING.txt", "These photos' files couldn't be read:\n" + "\n".join(missing) + "\n")
    yield pipe.take()
