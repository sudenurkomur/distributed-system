"""Versioned MQTT messages exchanged by the EV charging lab."""

from datetime import datetime
from decimal import Decimal
from enum import Enum
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, FiniteFloat, model_validator

DeviceId = Annotated[str, Field(pattern=r"^EV-[0-9]{2,}$")]
Percent = Annotated[FiniteFloat, Field(ge=0, le=100)]
Power = Annotated[Decimal, Field(ge=0, allow_inf_nan=False)]
Topic = tuple[str, int, bool]

TOPICS: dict[str, Topic] = {
    "telemetry": ("ev/{device_id}/telemetry", 1, False),
    "status": ("ev/{device_id}/status", 1, True),
    "heartbeat": ("ev/{device_id}/heartbeat", 0, False),
    "allocation": ("fog/allocation/{device_id}", 1, False),
    "applied": ("ev/{device_id}/applied", 1, False),
    "command": ("fog/command/{device_id}", 2, False),
    "event": ("system/events", 1, False),
    "dead_letter": ("system/dead-letter", 1, False),
}


class State(str, Enum):
    ONLINE = "ONLINE"
    REQUESTING = "REQUESTING"
    CHARGING = "CHARGING"
    DERATED = "DERATED"
    FALLBACK = "FALLBACK"
    STOPPED = "STOPPED"
    OFFLINE = "OFFLINE"
    FAULT = "FAULT"


class Message(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: Literal["1.0"]
    correlation_id: UUID


class DeviceMessage(Message):
    device_id: DeviceId
    timestamp_utc: AwareDatetime


class Telemetry(DeviceMessage):
    message_id: UUID
    boot_id: UUID | None = None
    edge_received_at: AwareDatetime | None = None
    sequence_number: Annotated[int, Field(ge=0, strict=True)]
    device_type: Literal["EV_BATTERY_CHARGING_CONTROLLER"]
    edge_id: Annotated[str, Field(pattern=r"^EDGE-[0-9]{2,}$")]
    voltage_v: Annotated[FiniteFloat, Field(gt=0)]
    current_a: FiniteFloat
    temperature_c: Annotated[FiniteFloat, Field(ge=-273.15)]
    soc_percent: Percent
    estimated_soh_percent: Percent
    requested_power_kw: Power
    max_allowed_power_kw: Power
    charging_state: State
    data_source: Literal["BATTERY_DATASET_REPLAY", "SYNTHETIC_DEMO"]

    current_capacity_ah: Power | None = None
    nominal_capacity_ah: Annotated[Decimal, Field(gt=0, allow_inf_nan=False)] | None = None
    inference_mode: Literal["DEVICE_REPORTED", "FALLBACK_FORMULA", "MODEL_ESTIMATE"] = "DEVICE_REPORTED"
    model_version: str | None = None

    @model_validator(mode="after")
    def check_requested_power(self):
        if (self.current_capacity_ah is None) != (self.nominal_capacity_ah is None):
            raise ValueError("capacities must be supplied together")
        if self.requested_power_kw > self.max_allowed_power_kw:
            raise ValueError("requested power exceeds device limit")
        return self


class DeviceStatus(DeviceMessage):
    state: State


class Heartbeat(DeviceMessage):
    sequence_number: Annotated[int, Field(ge=0, strict=True)]


class Allocation(Message):
    allocation_id: UUID
    device_id: DeviceId
    allocated_power_kw: Power
    station_capacity_kw: Literal[30]
    total_allocated_kw: Power
    algorithm_version: Annotated[str, Field(min_length=1)]
    reason_codes: Annotated[list[Annotated[str, Field(min_length=1)]], Field(min_length=1)]
    issued_at: AwareDatetime
    valid_until: AwareDatetime
    edge_received_at: AwareDatetime | None = None

    @model_validator(mode="after")
    def check_budget_and_window(self):
        if not self.allocated_power_kw <= self.total_allocated_kw <= self.station_capacity_kw:
            raise ValueError("allocation exceeds station budget")
        if self.issued_at >= self.valid_until:
            raise ValueError("allocation validity must end after issuance")
        return self

    def is_valid_at(self, now: datetime) -> bool:
        return self.issued_at <= now < self.valid_until


class AppliedPower(DeviceMessage):
    allocation_id: UUID
    edge_received_at: AwareDatetime | None = None
    applied_power_kw: Annotated[Decimal, Field(ge=0, le=15, allow_inf_nan=False)]


class StopCommand(Message):
    command_id: UUID
    device_id: DeviceId
    action: Literal["STOP"]
    issued_at: AwareDatetime
    reason: Annotated[str, Field(min_length=1)]


class SystemEvent(Message):
    timestamp_utc: AwareDatetime
    source: Annotated[str, Field(min_length=1)]
    code: Annotated[str, Field(min_length=1)]


class DeadLetter(SystemEvent):
    original_topic: Annotated[str, Field(min_length=1)]
    error: Annotated[str, Field(min_length=1)]
