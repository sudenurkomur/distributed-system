"""Shared contract for the station simulation and its dashboard projection."""

from typing import Literal

from pydantic import BaseModel, Field

STATIONS = ("IST-01", "IST-02", "IST-03")
TOPIC = "station.events.v1"
KEY_PREFIX = "ev-lab:station-stream:v1:"
STATE_TTL = 8
CYCLE = 46
PHASES = {0: "vehicle_entered", 7: "charging_started", 25: "charging_stopped", 33: "vehicle_exited"}


class Visit(BaseModel):
    bay: int
    vehicle_id: str
    stage: Literal["waiting", "arriving", "charging", "departing"]
    progress: float = Field(ge=0, le=1)


class StationState(BaseModel):
    station_id: str
    entered: int
    exited: int
    charging: int
    capacity: int
    simulated_power_kw: int
    visits: list[Visit]


def visit_at(station_id, bay, age):
    vehicle = f"{station_id}-EV-{bay + 1:02}"
    cycle, phase = divmod(age, CYCLE)
    stage, progress = "waiting", 0
    if age >= 0:
        if phase < 7:
            stage, progress = "arriving", phase / 7
        elif phase < 25:
            stage = "charging"
        elif phase < 33:
            stage, progress = "departing", (phase - 25) / 8
    return Visit(bay=bay, vehicle_id=vehicle, stage=stage, progress=progress), cycle, phase


def sample(station_id, elapsed, offset):
    visits = []
    transitions = []
    entered = exited = charging = 0
    for bay, delay in enumerate((1, 9, 17)):
        age = elapsed - offset - delay
        visit, cycle, phase = visit_at(station_id, bay, age)
        visits.append(visit)
        charging += int(visit.stage == "charging")
        if age < 0:
            continue
        entered += cycle + 1
        exited += cycle + int(phase >= 33)
        if phase in PHASES:
            vehicle = visit.vehicle_id
            transitions.append((PHASES[phase], vehicle, f"{vehicle}:{cycle}"))
    return StationState(station_id=station_id, entered=entered, exited=exited,
                        charging=charging, capacity=len(visits), simulated_power_kw=charging * 7,
                        visits=visits), transitions
