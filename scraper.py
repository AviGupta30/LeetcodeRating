"""
scraper.py — Full-leaderboard LeetCode contest scraper.

Strategy:
  - Reads ALL leaderboard pages for selected contests (not just a stratified sample).
  - For each user on the leaderboard, calls the GraphQL history API to retrieve
    their old_rating, new_rating, actual_rank, and contest_count.
  - Upserts everything into PostgreSQL via SQLAlchemy.
  - Uses curl_cffi (Chrome TLS impersonation) to bypass Cloudflare, plus
    exponential backoff on 429/403.
  - Concurrency is intentionally kept low (one page at a time, BATCH_SIZE = 25)
    to avoid IP bans from LeetCode.

Usage:
  python scraper.py                           # scrapes TARGET_CONTESTS list
  python scraper.py --contest weekly-497      # scrape a single specific contest
"""

import asyncio
import gc
import logging
import sys
from datetime import datetime, timezone
from typing import Optional

from curl_cffi.requests import AsyncSession
from sqlalchemy.dialects.postgresql import insert as pg_insert

from database import async_session_maker
from models import Contest, User, ContestResult

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
log = logging.getLogger(__name__)

# ── Edit this list to scrape specific contests ────────────────────────────────
TARGET_CONTESTS = [
    "weekly-contest-497",
    "biweekly-contest-180",
]

LEADERBOARD_URL = (
    "https://leetcode.com/contest/api/ranking/{slug}/"
    "?pagination={page}&region=global"
)
GRAPHQL_URL = "https://leetcode.com/graphql/"

BASE_HEADERS = {
    "Content-Type": "application/json",
    "Referer":      "https://leetcode.com/contest/",
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
}

DEFAULT_RATING = 1500.0
BATCH_SIZE     = 25          # users per DB transaction
PAGE_DELAY     = 0.4         # seconds between leaderboard page fetches
GQL_DELAY      = 0.3         # seconds between GraphQL calls

GRAPHQL_QUERY = """
query userContestRankingHistory($username: String!) {
  userContestRankingHistory(username: $username) {
    attended
    rating
    ranking
    contest { title startTime }
  }
}
"""


# ---------------------------------------------------------------------------
# Network helpers
# ---------------------------------------------------------------------------

async def _fetch(
    session: AsyncSession,
    url: str,
    *,
    json_payload: Optional[dict] = None,
    max_retries: int = 6,
) -> Optional[dict]:
    """GET or POST with exponential backoff on 429/403."""
    delay = 1.5
    for attempt in range(1, max_retries + 1):
        try:
            if json_payload is not None:
                resp = await session.post(url, json=json_payload, headers=BASE_HEADERS)
            else:
                resp = await session.get(url, headers=BASE_HEADERS)

            if resp.status_code == 200:
                return resp.json()

            if resp.status_code in (429, 403):
                log.warning(
                    "Rate-limited (%s) attempt %d/%d — sleeping %.1fs",
                    resp.status_code, attempt, max_retries, delay,
                )
                await asyncio.sleep(delay)
                delay = min(delay * 2, 60)
                continue

            log.error("HTTP %s for %s", resp.status_code, url)
            return None

        except Exception as exc:
            log.error("Network error attempt %d/%d: %s", attempt, max_retries, exc)
            await asyncio.sleep(delay)
            delay = min(delay * 2, 60)

    log.error("All retries exhausted for %s", url)
    return None


# ---------------------------------------------------------------------------
# Contest metadata
# ---------------------------------------------------------------------------

async def upsert_contest(session: AsyncSession, slug: str) -> Optional[int]:
    """
    Fetch page 1 of the leaderboard, extract start_time + total user count,
    upsert the Contest row, and return total number of participants.
    Returns None on failure.
    """
    url  = LEADERBOARD_URL.format(slug=slug, page=1)
    data = await _fetch(session, url)
    await asyncio.sleep(PAGE_DELAY)

    if data is None:
        log.error("Cannot fetch leaderboard page 1 for %s", slug)
        return None

    start_ts   = data.get("time")
    user_num   = data.get("user_num", 0)
    start_time = (
        datetime.fromtimestamp(start_ts, tz=timezone.utc).replace(tzinfo=None)
        if start_ts
        else datetime.utcnow()
    )

    async with async_session_maker() as db:
        stmt = pg_insert(Contest).values(
            id=slug, start_time=start_time
        ).on_conflict_do_nothing()
        await db.execute(stmt)
        await db.commit()

    log.info("Contest %s — %d participants, starts %s", slug, user_num, start_time.date())
    return user_num


# ---------------------------------------------------------------------------
# Leaderboard scraping — ALL pages
# ---------------------------------------------------------------------------

async def collect_all_handles(
    session: AsyncSession,
    slug: str,
    total_users: int,
) -> dict[str, int]:
    """
    Fetch every leaderboard page and collect {handle: actual_rank}.
    Each page has 25 users, so total pages = ceil(total_users / 25).
    """
    total_pages = (total_users + 24) // 25
    log.info("Fetching all %d leaderboard pages (~%d users)…", total_pages, total_users)

    handles: dict[str, int] = {}

    for page in range(1, total_pages + 1):
        url  = LEADERBOARD_URL.format(slug=slug, page=page)
        data = await _fetch(session, url)
        await asyncio.sleep(PAGE_DELAY)

        if data is None:
            log.warning("Skipping page %d (fetch failed)", page)
            continue

        for entry in data.get("total_rank", []):
            handle = entry.get("user_slug") or entry.get("username", "")
            rank   = int(entry.get("rank", 0))
            if handle and handle not in handles:
                handles[handle] = rank

        if page % 50 == 0 or page == total_pages:
            log.info("  Page %d/%d — %d handles collected", page, total_pages, len(handles))

    log.info("Total unique handles: %d", len(handles))
    return handles


# ---------------------------------------------------------------------------
# GraphQL — per-user rating history
# ---------------------------------------------------------------------------

async def fetch_user_contest_history(
    session: AsyncSession,
    handle: str,
    target_slug: str,
) -> Optional[dict]:
    """
    Pull the user's full GraphQL contest history, locate the target contest,
    and return {old_rating, new_rating, actual_rank, contest_count} or None.
    """
    payload = {"query": GRAPHQL_QUERY, "variables": {"username": handle}}
    data    = await _fetch(session, GRAPHQL_URL, json_payload=payload)
    await asyncio.sleep(GQL_DELAY)

    if data is None:
        return None

    history: list[dict] = data.get("data", {}).get("userContestRankingHistory") or []
    del data
    gc.collect()

    attended = [e for e in history if e.get("attended")]
    del history

    # Locate the target contest by title-slug matching
    target_idx: Optional[int] = None
    for i, entry in enumerate(attended):
        title = entry.get("contest", {}).get("title", "")
        if target_slug.lower() in title.lower().replace(" ", "-"):
            target_idx = i
            break

    if target_idx is None:
        return None

    target   = attended[target_idx]
    new_r    = float(target.get("rating", DEFAULT_RATING))
    act_rank = int(target.get("ranking", 0))

    if target_idx == 0:
        old_r = DEFAULT_RATING
        count = 0
    else:
        prior = attended[target_idx - 1]
        old_r = float(prior.get("rating", DEFAULT_RATING))
        count = target_idx

    del attended
    return {
        "old_rating":    old_r,
        "new_rating":    new_r,
        "actual_rank":   act_rank,
        "contest_count": count,
    }


GQL_CURRENT_RATING = """
query userContestRankingInfo($username: String!) {
    userContestRanking(username: $username) {
        rating
        attendedContestsCount
    }
}
"""


async def fetch_user_current_rating(
    session: AsyncSession,
    handle: str,
) -> dict | None:
    """
    Fetch the user's CURRENT LeetCode rating and contest count.
    Used as a fallback for pending contests where rating history
    hasn't been published by LeetCode yet.
    """
    payload = {"query": GQL_CURRENT_RATING, "variables": {"username": handle}}
    data = await _fetch(session, GRAPHQL_URL, json_payload=payload)
    await asyncio.sleep(GQL_DELAY)
    if data is None:
        return None
    ranking = data.get("data", {}).get("userContestRanking")
    if not ranking:
        return None
    return {
        "old_rating":    float(ranking.get("rating") or DEFAULT_RATING),
        "new_rating":    float(ranking.get("rating") or DEFAULT_RATING),  # unknown yet
        "actual_rank":   0,   # placeholder, overridden by leaderboard rank
        "contest_count": int(ranking.get("attendedContestsCount") or 0),
    }


# ---------------------------------------------------------------------------
# Batch DB writer
# ---------------------------------------------------------------------------

async def write_batch(slug: str, batch: list[dict]) -> None:
    """Upsert a batch of user records into `users` and `contest_results`."""
    async with async_session_maker() as db:
        user_rows = [
            {
                "handle":         rec["handle"],
                "current_rating": rec["new_rating"],
                "contest_count":  rec["contest_count"],
            }
            for rec in batch
        ]
        await db.execute(
            pg_insert(User)
            .values(user_rows)
            .on_conflict_do_update(
                index_elements=["handle"],
                set_={
                    "current_rating": pg_insert(User).excluded.current_rating,
                    "contest_count":  pg_insert(User).excluded.contest_count,
                },
            )
        )

        result_rows = [
            {
                "contest_id":  slug,
                "handle":      rec["handle"],
                "old_rating":  rec["old_rating"],
                "actual_rank": rec["actual_rank"],
                "new_rating":  rec["new_rating"],
            }
            for rec in batch
        ]
        await db.execute(
            pg_insert(ContestResult).values(result_rows).on_conflict_do_nothing()
        )

        await db.commit()


# ---------------------------------------------------------------------------
# Per-contest orchestration
# ---------------------------------------------------------------------------

async def scrape_contest(slug: str) -> None:
    log.info("═══ Starting: %s ═══", slug)

    async with AsyncSession(impersonate="chrome") as session:
        # Step 1: Upsert contest + get total participants
        total_users = await upsert_contest(session, slug)
        if total_users is None or total_users == 0:
            log.error("Skipping %s — no participant data.", slug)
            return

        # Step 2: Collect ALL leaderboard handles
        handles = await collect_all_handles(session, slug, total_users)

        if not handles:
            log.warning("No handles collected for %s.", slug)
            return

        # Step 3: Fetch GraphQL history for each user and batch-write to DB
        batch:     list[dict] = []
        processed: int        = 0
        skipped:   int        = 0

        for handle, actual_rank_from_lb in handles.items():
            result = await fetch_user_contest_history(session, handle, slug)

            if result is None:
                # Contest is PENDING — history not published by LeetCode yet.
                # Fall back to querying the user's current rating as old_rating.
                current = await fetch_user_current_rating(session, handle)
                if current is None:
                    skipped += 1
                    continue
                # Use the rank we already scraped from the leaderboard page.
                current["actual_rank"] = actual_rank_from_lb
                result = current

            batch.append({"handle": handle, **result})

            if len(batch) >= BATCH_SIZE:
                await write_batch(slug, batch)
                processed += len(batch)
                batch.clear()
                log.info("  Progress: %d written, %d skipped / %d total", processed, skipped, len(handles))

        # Flush remainder
        if batch:
            await write_batch(slug, batch)
            processed += len(batch)

    log.info(
        "═══ Done: %s — %d written, %d skipped (no history). ═══",
        slug, processed, skipped,
    )


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

async def main() -> None:
    # Allow CLI override: python scraper.py weekly-contest-497
    targets = sys.argv[1:] if len(sys.argv) > 1 else TARGET_CONTESTS
    log.info("Target contests: %s", targets)

    for slug in targets:
        await scrape_contest(slug)

    log.info("All contests scraped successfully.")


if __name__ == "__main__":
    asyncio.run(main())
