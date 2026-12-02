from __future__ import annotations

import sys
import unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from agentdsl.leave_planning import (
    DeterministicLeaveOptimizer,
    LeaveOptimizationInput,
    ProtectedDateRange,
)


class LeaveOptimizerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.optimizer = DeterministicLeaveOptimizer()
        self.holidays = (date(2027, 8, 2), date(2027, 8, 6))

    def test_flexible_duration_reproduces_three_for_nine_option(self) -> None:
        options = self.optimizer.optimize(
            LeaveOptimizationInput(
                period_start=date(2027, 8, 1),
                period_end=date(2027, 8, 31),
                available_leave_days=18,
                non_working_days=self.holidays,
                min_leave_days=3,
                max_options=50,
            )
        )
        option = next(item for item in options if item.leave_dates == (
            date(2027, 8, 3), date(2027, 8, 4), date(2027, 8, 5)
        ))
        self.assertEqual(
            (date(2027, 7, 31), date(2027, 8, 8)),
            (option.rest_starts_on, option.rest_ends_on),
        )
        self.assertEqual(9, option.continuous_rest_days)
        self.assertEqual(3.0, option.efficiency_ratio)
        self.assertEqual(15, option.balance_after)

    def test_flexible_duration_reproduces_eight_for_sixteen_option(self) -> None:
        options = self.optimizer.optimize(
            LeaveOptimizationInput(
                period_start=date(2027, 8, 1),
                period_end=date(2027, 8, 31),
                available_leave_days=18,
                non_working_days=self.holidays,
                min_leave_days=3,
                max_options=50,
            )
        )
        expected_dates = tuple(
            date(2027, 8, day) for day in (3, 4, 5, 9, 10, 11, 12, 13)
        )
        option = next(item for item in options if item.leave_dates == expected_dates)
        self.assertEqual(16, option.continuous_rest_days)
        self.assertEqual(8, option.charged_leave_days)
        self.assertEqual(2.0, option.efficiency_ratio)

    def test_fixed_duration_only_returns_requested_charge(self) -> None:
        options = self.optimizer.optimize(
            LeaveOptimizationInput(
                period_start=date(2027, 8, 1),
                period_end=date(2027, 8, 31),
                available_leave_days=18,
                non_working_days=self.holidays,
                requested_leave_days=10,
                max_options=5,
            )
        )
        self.assertTrue(options)
        self.assertEqual({10}, {option.charged_leave_days for option in options})

    def test_conflict_free_option_is_ranked_before_protected_conflict(self) -> None:
        options = self.optimizer.optimize(
            LeaveOptimizationInput(
                period_start=date(2027, 8, 1),
                period_end=date(2027, 8, 31),
                available_leave_days=18,
                non_working_days=self.holidays,
                requested_leave_days=10,
                protected_ranges=(
                    ProtectedDateRange(
                        event_id="evt_quarter_review",
                        starts_on=date(2027, 8, 16),
                        ends_on=date(2027, 8, 16),
                    ),
                ),
                max_options=20,
            )
        )
        first_conflict_index = next(
            (index for index, option in enumerate(options) if option.protected_event_conflicts),
            len(options),
        )
        self.assertTrue(all(not option.protected_event_conflicts for option in options[:first_conflict_index]))

    def test_result_is_deterministic(self) -> None:
        request = LeaveOptimizationInput(
            period_start=date(2027, 8, 1),
            period_end=date(2027, 8, 31),
            available_leave_days=18,
            non_working_days=self.holidays,
            requested_leave_days=3,
        )
        self.assertEqual(self.optimizer.optimize(request), self.optimizer.optimize(request))


if __name__ == "__main__":
    unittest.main()
