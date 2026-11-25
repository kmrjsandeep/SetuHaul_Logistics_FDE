"""Advisory, structured facility dispatch; never changes a booking."""
from datetime import datetime, timedelta
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator


class Input(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True)


class Interval(Input):
    dock: str
    start: AwareDatetime
    end: AwareDatetime

    @model_validator(mode='after')
    def ordered(self):
        if self.end <= self.start:
            raise ValueError('interval must end after it starts')
        return self


class Truck(Input):
    shipment: str
    booking_status: Literal['UNCOMMITTED', 'PENDING_CONFIRMATION'] = 'UNCOMMITTED'
    available: AwareDatetime  # gate-in when present, latest ETA otherwise
    confidence: Literal['HIGH', 'MEDIUM', 'LOW']
    minutes: int = Field(gt=0)
    priority: Literal['CRITICAL', 'HIGH', 'NORMAL', 'LOW']
    compatible_docks: tuple[str, ...] = Field(min_length=1)
    due_start: AwareDatetime | None = None
    due_end: AwareDatetime | None = None
    told_dock: str | None = None
    told_start: AwareDatetime | None = None

    @model_validator(mode='after')
    def valid_window(self):
        if (self.due_start is None) != (self.due_end is None):
            raise ValueError('both due window endpoints are required')
        if self.due_start and self.due_end <= self.due_start:
            raise ValueError('invalid due window')
        if (self.told_dock is None) != (self.told_start is None):
            raise ValueError('both told schedule fields are required')
        return self


class Snapshot(Input):
    now: AwareDatetime
    slots: tuple[Interval, ...]
    blocked: tuple[Interval, ...] = ()  # includes all protected, held and confirmed work
    trucks: tuple[Truck, ...]
    last_start: AwareDatetime  # later starts require human approval; exclude here

    @model_validator(mode='after')
    def unique(self):
        if len({t.shipment for t in self.trucks}) != len(self.trucks):
            raise ValueError('duplicate shipment')
        return self


class Assignment(Input):
    shipment: str
    dock: str
    start: AwareDatetime
    end: AwareDatetime
    confidence: Literal['HIGH', 'MEDIUM', 'LOW']


class Result(Input):
    assignments: tuple[Assignment, ...]
    unscheduled: tuple[str, ...]


PRIORITY = {'CRITICAL': 0, 'HIGH': 1, 'NORMAL': 2, 'LOW': 3}


def overlaps(a: Interval, b: Interval) -> bool:
    return a.dock == b.dock and a.start < b.end and b.start < a.end


def propose(snapshot: Snapshot, rule: Literal['dispatch', 'fifo', 'appointment', 'priority'] = 'dispatch') -> Result:
    """Rank at each earliest feasible slot. Caller supplies complete, validated facility state.

    Slots are discrete starts with enough contiguous open time for the unload.
    Block protected commitments separately. Pending requests may be candidates;
    their changes are proposals for coordinator approval. Results reserve nothing.
    """
    if rule not in ('dispatch', 'fifo', 'appointment', 'priority'):
        raise ValueError('unknown rule')
    remaining = list(snapshot.trucks)
    occupied = list(snapshot.blocked)
    result = []
    for slot in sorted(snapshot.slots, key=lambda s: (s.start, s.dock, s.end)):
        if slot.start < snapshot.now or slot.start > snapshot.last_start:
            continue
        eligible = []
        for t in remaining:
            end = slot.start + timedelta(minutes=t.minutes)
            candidate = Interval(dock=slot.dock, start=slot.start, end=end)
            if (slot.dock in t.compatible_docks and t.available <= slot.start and end <= slot.end
                    and not any(overlaps(candidate, b) for b in occupied)):
                eligible.append(t)
        if not eligible:
            continue
        def key(t):
            due = t.due_end or datetime.max.replace(tzinfo=slot.start.tzinfo)
            stable = (t.available, t.shipment)
            if rule in ('dispatch', 'priority'):
                # Priority is absolute; due window and an already-told plan break ties.
                return (PRIORITY[t.priority], due, 0 if (t.told_dock, t.told_start) == (slot.dock, slot.start) else 1, *stable)
            if rule == 'appointment':
                return (due, PRIORITY[t.priority], *stable)
            return (*stable,)
        chosen = min(eligible, key=key)
        end = slot.start + timedelta(minutes=chosen.minutes)
        result.append(Assignment(shipment=chosen.shipment, dock=slot.dock, start=slot.start, end=end, confidence=chosen.confidence))
        occupied.append(Interval(dock=slot.dock, start=slot.start, end=end))
        remaining.remove(chosen)
    return Result(assignments=tuple(result), unscheduled=tuple(sorted(t.shipment for t in remaining)))


class Metrics(Input):
    waiting_minutes: float
    missed_appointments: int
    schedule_changes: int
    priority_violations: int
    dock_utilisation: float


def metrics(snapshot: Snapshot, result: Result) -> Metrics:
    """Measure proposals over the supplied observation slots, excluding protected capacity."""
    trucks = {t.shipment: t for t in snapshot.trucks}
    assigned = {a.shipment: a for a in result.assignments}
    waiting = sum((a.start - max(trucks[a.shipment].available, snapshot.now)).total_seconds() / 60 for a in result.assignments)
    misses = sum(1 for t in snapshot.trucks if t.due_end is not None and
                 (t.shipment not in assigned or assigned[t.shipment].start >= t.due_end))
    changes = sum(1 for a in result.assignments if trucks[a.shipment].told_start is not None and
                  (a.dock, a.start) != (trucks[a.shipment].told_dock, trucks[a.shipment].told_start))
    occupied = list(snapshot.blocked)
    remaining = set(trucks)
    violations = 0
    for a in result.assignments:
        chosen = trucks[a.shipment]
        slot = next(s for s in snapshot.slots if s.dock == a.dock and s.start == a.start and s.end >= a.end)
        for name in remaining - {a.shipment}:
            other = trucks[name]
            candidate = Interval(dock=a.dock, start=a.start, end=a.start + timedelta(minutes=other.minutes))
            if (PRIORITY[other.priority] < PRIORITY[chosen.priority] and other.available <= a.start
                    and a.dock in other.compatible_docks and candidate.end <= slot.end
                    and not any(overlaps(candidate, b) for b in occupied)):
                violations += 1
                break
        occupied.append(Interval(dock=a.dock, start=a.start, end=a.end))
        remaining.remove(a.shipment)
    # Union overlapping candidate windows, subtracting protected intervals exactly once.
    capacity = 0.0
    for dock in {s.dock for s in snapshot.slots}:
        windows = [(max(s.start, snapshot.now), s.end) for s in snapshot.slots
                   if s.dock == dock and s.start >= snapshot.now and s.start <= snapshot.last_start]
        boundaries = sorted({v for pair in windows for v in pair} | {v for b in snapshot.blocked if b.dock == dock for v in (b.start, b.end)})
        for start, end in zip(boundaries, boundaries[1:]):
            if (any(a <= start and end <= b for a, b in windows)
                    and not any(b.dock == dock and b.start < end and start < b.end for b in snapshot.blocked)):
                capacity += (end - start).total_seconds() / 60
    used = sum((a.end - a.start).total_seconds() / 60 for a in result.assignments)
    return Metrics(waiting_minutes=waiting, missed_appointments=misses, schedule_changes=changes,
                   priority_violations=violations, dock_utilisation=used / capacity if capacity else 0.0)
