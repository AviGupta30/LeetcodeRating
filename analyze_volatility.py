"""
analyze_volatility.py — Reverse-engineer LeetCode's proprietary f(k) volatility multiplier.

Pipeline:
  1. Fetch all ContestResults joined with User (for contest_count).
  2. For each distinct contest, build an integer-binned rating_counts frequency map.
  3. Use OpenCodeforcesMath.calculate_raw_delta() to get the theoretical delta.
  4. Compare to actual_delta to compute the observed multiplier.
  5. Bucket multipliers by contest_count (k) and print a summary table.
"""

import asyncio
import math
from collections import defaultdict

from sqlalchemy import select

from database import async_session_maker
from models import ContestResult, User
from rating_math import OpenCodeforcesMath

# ---------------------------------------------------------------------------
# Thresholds
# ---------------------------------------------------------------------------

# Skip if the theoretical delta is in (-SKIP_THRESHOLD, +SKIP_THRESHOLD)
# to avoid division-by-zero spikes.
SKIP_THRESHOLD = 0.5


# ---------------------------------------------------------------------------
# Data loading
# ---------------------------------------------------------------------------

async def load_results() -> list[dict]:
    """
    Fetch every ContestResult joined with its User row (for contest_count).
    Returns a list of flat dicts with all fields we need.
    """
    async with async_session_maker() as db:
        stmt = (
            select(
                ContestResult.contest_id,
                ContestResult.handle,
                ContestResult.old_rating,
                ContestResult.new_rating,
                ContestResult.actual_rank,
                User.contest_count,
            )
            .join(User, ContestResult.handle == User.handle)
        )
        rows = (await db.execute(stmt)).fetchall()

    results = [
        {
            "contest_id":    row.contest_id,
            "handle":        row.handle,
            "old_rating":    row.old_rating,
            "new_rating":    row.new_rating,
            "actual_rank":   row.actual_rank,
            "contest_count": row.contest_count,
        }
        for row in rows
    ]
    print(f"[INFO] Loaded {len(results):,} contest results from database.")
    return results


# ---------------------------------------------------------------------------
# Frequency map builder
# ---------------------------------------------------------------------------

def build_rating_counts(contest_results: list[dict]) -> dict[int, int]:
    """
    Build an integer-binned frequency map of old_ratings for a single contest.
    Key  : round(old_rating)   — eliminates float-precision bloat
    Value: count of users at that binned rating
    """
    counts: dict[int, int] = defaultdict(int)
    for rec in contest_results:
        binned = round(rec["old_rating"])
        counts[binned] += 1
    return dict(counts)


# ---------------------------------------------------------------------------
# Main analysis
# ---------------------------------------------------------------------------

async def analyze() -> None:
    all_results = await load_results()

    if not all_results:
        print("[ERROR] No data found. Run scraper.py first.")
        return

    # ── Step 1: Group results by contest_id ────────────────────────────────
    by_contest: dict[str, list[dict]] = defaultdict(list)
    for rec in all_results:
        by_contest[rec["contest_id"]].append(rec)

    print(f"[INFO] Distinct contests in dataset: {len(by_contest)}")

    # ── Step 2: Per-contest frequency map + multiplier calculation ─────────
    # multipliers_by_k[k] → list of observed multiplier values
    multipliers_by_k: dict[int, list[float]] = defaultdict(list)

    total_processed = 0
    total_skipped   = 0

    for contest_id, contest_results in by_contest.items():
        rating_counts = build_rating_counts(contest_results)

        for rec in contest_results:
            old_rating    = rec["old_rating"]
            new_rating    = rec["new_rating"]
            actual_rank   = rec["actual_rank"]
            contest_count = rec["contest_count"]

            actual_delta = new_rating - old_rating

            # Guard: skip records with obviously bad data
            if actual_rank <= 0 or old_rating <= 0:
                total_skipped += 1
                continue

            try:
                theoretical_delta = OpenCodeforcesMath.calculate_raw_delta(
                    old_rating, actual_rank, rating_counts
                )
            except Exception as exc:
                print(f"[WARN] Math error for {rec['handle']} in {contest_id}: {exc}")
                total_skipped += 1
                continue

            # ── Edge-case filters ──────────────────────────────────────────

            # 1. Skip near-zero theoretical deltas (division-by-zero risk)
            if abs(theoretical_delta) < SKIP_THRESHOLD:
                total_skipped += 1
                continue

            # 2. Skip sign-flip anomalies (LeetCode soft-drop artifacts)
            if (actual_delta > 0) != (theoretical_delta > 0):
                total_skipped += 1
                continue

            multiplier = actual_delta / theoretical_delta
            multipliers_by_k[contest_count].append(multiplier)
            total_processed += 1

    print(f"[INFO] Valid data points : {total_processed:,}")
    print(f"[INFO] Skipped (anomaly) : {total_skipped:,}")

    # ── Step 3: Aggregate and display ─────────────────────────────────────
    if not multipliers_by_k:
        print("[ERROR] No valid multipliers computed. Check your data.")
        return

    col_k      = "Contest Count (k)"
    col_fk     = "Avg Multiplier f(k)"
    col_n      = "Sample Size"
    divider    = "─" * 56
    header_fmt = f"  {{:<22}}  {{:<22}}  {{:<10}}"
    row_fmt    = f"  {{:<22}}  {{:<22.6f}}  {{:<10}}"

    print()
    print("  ╔══════════════════════════════════════════════════════╗")
    print("  ║      LeetCode Volatility Multiplier — f(k) Table    ║")
    print("  ╠══════════════════════════════════════════════════════╣")
    print(header_fmt.format(col_k, col_fk, col_n))
    print(f"  {divider}")

    for k in sorted(multipliers_by_k.keys()):
        values = multipliers_by_k[k]
        avg    = sum(values) / len(values)
        print(row_fmt.format(k, avg, len(values)))

    print("  ╚══════════════════════════════════════════════════════╝")
    print()

    # ── Step 4: Highlight the most data-rich bucket as baseline ───────────
    best_k = max(multipliers_by_k, key=lambda k: len(multipliers_by_k[k]))
    best_avg = sum(multipliers_by_k[best_k]) / len(multipliers_by_k[best_k])
    print(
        f"[INFO] Highest-confidence bucket → k={best_k} "
        f"(n={len(multipliers_by_k[best_k])}, avg f(k)={best_avg:.6f})"
    )


if __name__ == "__main__":
    asyncio.run(analyze())
