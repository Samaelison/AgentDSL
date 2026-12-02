"""Deterministic leave option generation and ranking."""

from datetime import date, timedelta

from .public import LeaveOptimizationInput, LeaveOption


class DeterministicLeaveOptimizer:
    def optimize(self, request: LeaveOptimizationInput) -> tuple[LeaveOption, ...]:
        working_dates = tuple(
            day
            for day in _date_range(request.period_start, request.period_end)
            if not _is_non_working(day, request.non_working_days)
        )
        if not working_dates or request.available_leave_days == 0:
            return ()

        if request.requested_leave_days is not None:
            durations = (request.requested_leave_days,)
        else:
            maximum = min(request.available_leave_days, len(working_dates))
            durations = tuple(range(request.min_leave_days, maximum + 1))

        unique: dict[tuple[date, ...], LeaveOption] = {}
        for duration in durations:
            for start_index in range(len(working_dates)):
                leave_dates = working_dates[start_index : start_index + duration]
                if len(leave_dates) != duration:
                    break
                if not _forms_single_leave_block(leave_dates, request.non_working_days):
                    continue
                option = _build_option(request, leave_dates)
                unique[leave_dates] = option

        ranked = sorted(
            unique.values(),
            key=lambda option: (
                bool(option.protected_event_conflicts),
                -option.efficiency_ratio,
                -option.continuous_rest_days,
                option.charged_leave_days,
                option.rest_starts_on,
            ),
        )
        return tuple(ranked[: request.max_options])


def _build_option(
    request: LeaveOptimizationInput, leave_dates: tuple[date, ...]
) -> LeaveOption:
    leave_set = set(leave_dates)
    rest_start = leave_dates[0]
    while _is_non_working(rest_start - timedelta(days=1), request.non_working_days):
        rest_start -= timedelta(days=1)
    rest_end = leave_dates[-1]
    while _is_non_working(rest_end + timedelta(days=1), request.non_working_days):
        rest_end += timedelta(days=1)

    continuous_rest_days = (rest_end - rest_start).days + 1
    charged = len(leave_dates)
    used_non_working = tuple(
        day
        for day in _date_range(rest_start, rest_end)
        if day not in leave_set and _is_non_working(day, request.non_working_days)
    )
    conflicts = tuple(
        protected.event_id
        for protected in request.protected_ranges
        if protected.starts_on <= rest_end and rest_start <= protected.ends_on
    )
    return LeaveOption(
        leave_dates=leave_dates,
        rest_starts_on=rest_start,
        rest_ends_on=rest_end,
        charged_leave_days=charged,
        continuous_rest_days=continuous_rest_days,
        rest_gain=continuous_rest_days - charged,
        efficiency_ratio=round(continuous_rest_days / charged, 4),
        balance_after=request.available_leave_days - charged,
        used_non_working_days=used_non_working,
        protected_event_conflicts=conflicts,
    )


def _forms_single_leave_block(
    leave_dates: tuple[date, ...], configured_non_working: tuple[date, ...]
) -> bool:
    for earlier, later in zip(leave_dates, leave_dates[1:], strict=False):
        cursor = earlier + timedelta(days=1)
        while cursor < later:
            if not _is_non_working(cursor, configured_non_working):
                return False
            cursor += timedelta(days=1)
    return True


def _is_non_working(day: date, configured_non_working: tuple[date, ...]) -> bool:
    return day.weekday() >= 5 or day in configured_non_working


def _date_range(starts_on: date, ends_on: date):
    current = starts_on
    while current <= ends_on:
        yield current
        current += timedelta(days=1)
