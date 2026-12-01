"""The history's arithmetic: buckets, hourly summaries, energy use, on-time and gaps. No I/O here.

Intervals are (start, end) pairs of UTC datetimes; an end of None means "still going".
"""
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

BUCKET_S = 300
BUCKET = timedelta(seconds=BUCKET_S)
HOUR = timedelta(hours=1)
# A reading still counts as current for this long after its report (the slowest sensor measured
# reports within about an hour).
FRESH = timedelta(hours=2)
# How far back an hour's energy use looks, to tell a brief wrong reading from a real reset.
ENERGY_LOOKBACK = timedelta(hours=24)
EPSILON = 1e-9

FLAG_RESET = 1
FLAG_AFTER_GAP = 2

Interval = tuple[datetime, datetime | None]


def floor_bucket(t: datetime) -> datetime:
    return datetime.fromtimestamp(int(t.timestamp()) // BUCKET_S * BUCKET_S, timezone.utc)


def floor_hour(t: datetime) -> datetime:
    return datetime.fromtimestamp(int(t.timestamp()) // 3600 * 3600, timezone.utc)


def day_bounds(day: date, tz: ZoneInfo) -> tuple[datetime, datetime]:
    """A local day in UTC: 23, 24 or 25 hours long."""
    start = datetime.combine(day, time(), tzinfo=tz).astimezone(timezone.utc)
    end = datetime.combine(day + timedelta(days=1), time(), tzinfo=tz).astimezone(timezone.utc)
    return start, end


# ------------------------------------------------------------------ intervals

def clip(intervals: list[Interval], start: datetime, end: datetime) -> list[tuple[datetime, datetime]]:
    """The parts inside [start, end), merged and in order."""
    cut = sorted((max(s, start), min(e or end, end)) for s, e in intervals)
    out: list[tuple[datetime, datetime]] = []
    for s, e in cut:
        if e <= s:
            continue
        if out and s <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], e))
        else:
            out.append((s, e))
    return out


def subtract(start: datetime, end: datetime, cuts: list[Interval]) -> list[tuple[datetime, datetime]]:
    """[start, end) without the cuts."""
    out, at = [], start
    for s, e in clip(cuts, start, end):
        if s > at:
            out.append((at, s))
        at = e
    if end > at:
        out.append((at, end))
    return out


def seconds(intervals: list[tuple[datetime, datetime]]) -> float:
    return sum((e - s).total_seconds() for s, e in intervals)


# ------------------------------------------------------------------ 5-minute buckets

@dataclass
class Row:
    """One saved 5-minute bucket."""
    start: datetime
    avg: float | None
    min: float | None
    max: float | None
    last: float
    covered_s: int


class Accumulator:
    """Builds one series' current bucket. Times must never go backwards (the recorder's clock)."""

    def __init__(self, at: datetime):
        self.value: float | None = None
        self.value_at = at
        self._reset(at)

    def _reset(self, at: datetime):
        self.cursor = at
        self.weighted = self.covered = 0.0
        self.min: float | None = None
        self.max: float | None = None
        self.last: float | None = None
        self.reported = False

    def _include(self, v: float):
        self.min = v if self.min is None else min(self.min, v)
        self.max = v if self.max is None else max(self.max, v)

    def _advance(self, to: datetime):
        """Count the current value up to `to`, for as long as it's fresh."""
        if to <= self.cursor:
            return
        if self.value is not None:
            known = (min(to, self.value_at + FRESH) - self.cursor).total_seconds()
            if known > 0:
                self.weighted += self.value * known
                self.covered += known
                self._include(self.value)
        self.cursor = to

    def seed(self, row: Row):
        """Carry on with a bucket saved earlier (a restart partway through it)."""
        if row.avg is None:
            return
        self.weighted, self.covered = row.avg * row.covered_s, float(row.covered_s)
        self.min, self.max, self.last, self.reported = row.min, row.max, row.last, True

    def report(self, at: datetime, value: float):
        self._advance(at)
        self.value, self.value_at, self.last, self.reported = value, at, value, True
        self._include(value)

    def forget(self, at: datetime):
        """A gap starts: the value can't be carried past it."""
        self._advance(at)
        self.value = None

    def close(self, bucket: datetime, end: datetime, next_start: datetime | None = None) -> Row | None:
        """End the bucket at `end`. None if nothing new was reported in it."""
        self._advance(end)
        row = None
        if self.reported:
            avg = self.weighted / self.covered if self.covered > 0 else self.last
            row = Row(bucket, avg, self.min, self.max, self.last, min(BUCKET_S, round(self.covered)))
        self._reset(next_start or end)
        return row


# ------------------------------------------------------------------ hourly summaries

@dataclass
class Hourly:
    avg: float | None
    min: float | None
    max: float | None
    last: float
    covered_s: int
    delta: float | None = None
    flags: int = 0


def summarise_hour(rows: list[Row], hour: datetime, gaps: list[Interval]) -> Hourly | None:
    """One series' hour. `rows` must also reach back at least FRESH before the hour: buckets without
    a row carry the last value on while it's fresh, up to the next gap."""
    by_start = {r.start: r for r in rows}
    before = [r for r in rows if r.start < hour]
    carried = max(before, key=lambda r: r.start) if before else None
    weighted = covered = 0.0
    lows, highs = [], []
    last = None
    for i in range(3600 // BUCKET_S):
        bucket = hour + i * BUCKET
        row = by_start.get(bucket)
        if row is not None:
            if row.avg is not None:
                weighted += row.avg * row.covered_s
                covered += row.covered_s
            lows.append(row.last if row.min is None else row.min)
            highs.append(row.last if row.max is None else row.max)
            last, carried = row.last, row
        elif carried is not None:
            # The report's exact time isn't saved, so count from the start of its bucket (careful
            # by up to 5 minutes), and treat any gap since then as coming after it.
            end = min(bucket + BUCKET, carried.start + FRESH)
            stops = clip(gaps, carried.start, max(end, carried.start))
            if stops:
                end = min(end, stops[0][0])
            known = (end - bucket).total_seconds()
            if known > 0:
                weighted += carried.last * known
                covered += known
                lows.append(carried.last)
                highs.append(carried.last)
                last = carried.last
    if last is None:
        return None
    return Hourly(weighted / covered if covered else last, min(lows), max(highs), last, min(3600, round(covered)))


def energy_used(rows: list[Row], base: tuple[datetime, float] | None, hour: datetime,
                gaps: list[Interval]) -> tuple[float, int]:
    """(kWh used, flags) for the hour, from a running total: the sum of its increases.

    `rows` reach back ENERGY_LOOKBACK before the hour, and `base` is the last (time, total) before
    them. A drop adds nothing and starts again from the new value. If the total then jumps straight
    back to where it was, the low reading was wrong: only what's above the old total was used."""
    used, flags = 0.0, 0
    prev = base
    peak: float | None = None    # the total before a drop
    low = 0.0                    # where the drop went to
    for r in sorted(rows, key=lambda r: r.start):
        if r.start >= hour + HOUR:
            break
        step, flag = 0.0, 0
        if prev is not None:
            prev_at, total = prev
            dipped = r.min is not None and r.min < total - EPSILON
            if r.last < total - EPSILON:
                flag |= FLAG_RESET
                if peak is None:
                    peak = total
                low = r.last
            else:
                step = r.last - total
                if peak is not None and r.last >= peak - EPSILON:
                    if peak - total > 0.5 * (peak - low):
                        step = max(0.0, r.last - peak)
                    peak = None
                if dipped:  # down and back up within one bucket
                    flag |= FLAG_RESET
                if step > EPSILON and clip(gaps, prev_at, r.start + BUCKET):
                    flag |= FLAG_AFTER_GAP
        if r.start >= hour:
            used += step
            flags |= flag
        prev = (r.start, r.last)
    return used, flags


# ------------------------------------------------------------------ daily on-time

def on_time(start: datetime, end: datetime, before: bool | None, changes: list[tuple[datetime, bool]],
            gaps: list[Interval]) -> tuple[int, int] | None:
    """(seconds on, seconds unknown) for one device's day. `before` is whether it was on when the day
    began (None: not recorded yet, so unknown until its first change). None if there's no record."""
    changes = sorted((c for c in changes if start <= c[0] < end), key=lambda c: c[0])
    if before is None and not changes:
        return None
    unknown: list[Interval] = list(gaps)
    if before is None:
        unknown.append((start, changes[0][0]))
    on: list[Interval] = []
    at, state = start, bool(before)
    for t, value in [*changes, (end, False)]:
        if state:
            on.append((at, t))
        at, state = t, value
    missing = clip(unknown, start, end)
    known_on = [part for s, e in clip(on, start, end) for part in subtract(s, e, missing)]
    return int(seconds(known_on)), int(seconds(missing))
