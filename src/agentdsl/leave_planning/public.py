from datetime import date
from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field, model_validator


class ProtectedDateRange(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    event_id: str
    starts_on: date
    ends_on: date

    @model_validator(mode="after")
    def validate_period(self) -> "ProtectedDateRange":
        if self.ends_on < self.starts_on:
            raise ValueError("Protected range ends before it starts")
        return self


class LeaveOptimizationInput(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    period_start: date
    period_end: date
    available_leave_days: int = Field(ge=0)
    non_working_days: tuple[date, ...]
    requested_leave_days: int | None = Field(default=None, ge=1)
    min_leave_days: int = Field(default=3, ge=1)
    max_options: int = Field(default=10, ge=1, le=50)
    protected_ranges: tuple[ProtectedDateRange, ...] = ()

    @model_validator(mode="after")
    def validate_request(self) -> "LeaveOptimizationInput":
        if self.period_end < self.period_start:
            raise ValueError("Optimization period ends before it starts")
        if self.requested_leave_days is not None:
            if self.requested_leave_days > self.available_leave_days:
                raise ValueError("Requested leave exceeds available balance")
        elif self.min_leave_days > self.available_leave_days and self.available_leave_days:
            raise ValueError("Minimum option exceeds available balance")
        return self


class LeaveOption(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    leave_dates: tuple[date, ...]
    rest_starts_on: date
    rest_ends_on: date
    charged_leave_days: int = Field(ge=0)
    continuous_rest_days: int = Field(ge=0)
    rest_gain: int = Field(ge=0)
    efficiency_ratio: float = Field(ge=1)
    balance_after: int = Field(ge=0)
    used_non_working_days: tuple[date, ...]
    protected_event_conflicts: tuple[str, ...] = ()


class LeaveOptimizer(Protocol):
    def optimize(self, request: LeaveOptimizationInput) -> tuple[LeaveOption, ...]: ...
