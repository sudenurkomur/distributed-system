"""Deterministic capped weighted allocation for the simulated Fog coordinator."""

from math import isfinite
from dataclasses import dataclass
from decimal import Decimal

from packages.mqtt_contracts import Telemetry

D = Decimal
WATTS_PER_KW = 1000


@dataclass(frozen=True)
class Candidate:
    telemetry: Telemetry
    seconds_since_heartbeat: float
    wait_seconds: float = 0


@dataclass(frozen=True)
class Policy:
    capacity_watts: int = 30_000
    heartbeat_timeout: float = 10
    warning_c: float = 40
    critical_c: float = 50
    minimum_watts: int = 1000
    weights: tuple = (D("0.50"), D("0.20"), D("0.15"), D("0.15"))

    def __post_init__(self):
        if not 0 < self.capacity_watts <= 30_000 or not 0 <= self.minimum_watts <= self.capacity_watts:
            raise ValueError("invalid station power limits")
        if (not all(map(isfinite, (self.heartbeat_timeout, self.warning_c, self.critical_c)))
                or self.heartbeat_timeout <= 0 or self.warning_c >= self.critical_c):
            raise ValueError("invalid timing or temperature thresholds")
        if len(self.weights) != 4 or any(not weight.is_finite() or weight < 0 for weight in self.weights):
            raise ValueError("four finite nonnegative priority weights required")


@dataclass(frozen=True)
class Decision:
    watts: int
    score: Decimal
    reasons: tuple


def limit_and_score(candidate: Candidate, policy: Policy):
    telemetry = candidate.telemetry
    temperature = telemetry.temperature_c
    if not 0 <= candidate.seconds_since_heartbeat <= policy.heartbeat_timeout:
        return 0, D(0), ("OFFLINE",)
    if temperature >= policy.critical_c:
        return 0, D(0), ("CRITICAL_TEMPERATURE",)
    if temperature >= policy.warning_c:
        temperature_factor = D("0.60") if temperature < (policy.warning_c + policy.critical_c) / 2 else D("0.30")
        derating = temperature_factor
        reason = "TEMPERATURE_DERATED"
    else:
        temperature_factor = D("1.0") if temperature < policy.warning_c - 5 else D("0.85")
        derating = D(1)
        reason = "NORMAL_TEMPERATURE"
    limit = int(min(telemetry.requested_power_kw, telemetry.max_allowed_power_kw * derating) * WATTS_PER_KW)
    factors = (
        1 - D(str(telemetry.soc_percent)) / 100,
        max(D("0.5"), D(str(telemetry.estimated_soh_percent)) / 100),
        D(str(min(60, max(0, candidate.wait_seconds)))) / 60,
        temperature_factor,
    )
    score = sum((factor * weight for factor, weight in zip(factors, policy.weights)), D(0))
    reasons = (reason, "LOW_SOC_PRIORITY") if telemetry.soc_percent < 35 else (reason,)
    return limit, score, reasons


def distribute(caps, shares, remaining):
    awards = dict.fromkeys(caps, 0)
    while remaining:
        open_caps = {key: cap - awards[key] for key, cap in caps.items() if cap > awards[key]}
        if not open_caps:
            break
        active_weights = {key: shares[key] for key in open_caps}
        if not sum(active_weights.values()):
            active_weights = dict.fromkeys(open_caps, D(1))
        weight_total = sum(active_weights.values())
        quotas = {key: remaining * weight / weight_total for key, weight in active_weights.items()}
        grant = {key: min(open_caps[key], int(quota)) for key, quota in quotas.items()}
        if not sum(grant.values()):
            key = min(open_caps, key=lambda item, round_quotas=quotas: (-round_quotas[item], item))
            grant[key] = 1
        for key, watts in grant.items():
            awards[key] += watts
            remaining -= watts
    return awards


def allocate(candidates, policy=Policy()):
    by_id = {}
    for candidate in candidates:
        device_id = candidate.telemetry.device_id
        if device_id in by_id:
            raise ValueError("duplicate device in allocation cycle")
        by_id[device_id] = limit_and_score(candidate, policy)
    ids = sorted(by_id)
    caps = {key: by_id[key][0] for key in ids}
    scores = {key: by_id[key][1] for key in ids}
    minimum = {key: min(caps[key], policy.minimum_watts) for key in ids}
    initial = distribute(minimum, dict.fromkeys(ids, D(1)), policy.capacity_watts)
    remaining = policy.capacity_watts - sum(initial.values())
    extra = distribute({key: caps[key] - initial[key] for key in ids}, scores, remaining)
    return {key: Decision(initial[key] + extra[key], scores[key], by_id[key][2]) for key in ids}
