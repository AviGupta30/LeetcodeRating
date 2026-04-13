import math
from typing import Dict


class OpenCodeforcesMath:
    @staticmethod
    def get_expected_rank_optimized(target_rating: float, rating_counts: Dict[int, int]) -> float:
        """
        Calculates the expected rank against the field.
        Note: rating_counts uses integer keys to bin the floats and achieve O(N*U) time.
        """
        seed = 1.0
        for other_rating, count in rating_counts.items():
            prob_other_beats_target = 1.0 / (1.0 + 10.0 ** ((target_rating - other_rating) / 400.0))
            seed += prob_other_beats_target * count

        return seed

    @staticmethod
    def get_geometric_mean(expected_rank: float, actual_rank: int) -> float:
        """LeetCode's method to soften rating drops."""
        return math.sqrt(expected_rank * actual_rank)

    @staticmethod
    def calculate_raw_delta(old_rating: float, actual_rank: int, rating_counts: Dict[int, int]) -> float:
        """Binary search to find the new rating that matches the target rank."""

        # Determine the integer key used for this user in the frequency map
        binned_old_rating = round(old_rating)

        # 1. Initial State: Remove the exact probability of old beating old
        prob_old_beats_old = 1.0 / (1.0 + 10.0 ** ((old_rating - binned_old_rating) / 400.0))
        expected_rank = (
            OpenCodeforcesMath.get_expected_rank_optimized(old_rating, rating_counts)
            - prob_old_beats_old
        )

        target_rank = OpenCodeforcesMath.get_geometric_mean(expected_rank, actual_rank)

        left_bound = 0.0
        right_bound = 4000.0

        while right_bound - left_bound > 0.5:
            mid_rating = (left_bound + right_bound) / 2.0

            # 2. Binary Search: Remove the probability of the old rating beating the hypothetical mid_rating
            prob_old_beats_mid = 1.0 / (1.0 + 10.0 ** ((mid_rating - binned_old_rating) / 400.0))
            mid_expected_rank = (
                OpenCodeforcesMath.get_expected_rank_optimized(mid_rating, rating_counts)
                - prob_old_beats_mid
            )

            if mid_expected_rank > target_rank:
                left_bound = mid_rating
            else:
                right_bound = mid_rating

        new_calculated_rating = (left_bound + right_bound) / 2.0
        return new_calculated_rating - old_rating

    @staticmethod
    def get_volatility_multiplier(contest_count: int) -> float:
        """
        Smoothed f(k) curve. Starts at 0.5 for new users (k=0),
        and exponentially decays to ~0.222 (2/9) for veterans.
        """
        if contest_count <= 0:
            return 0.5
        return 0.222 + 0.278 * (0.85 ** contest_count)
