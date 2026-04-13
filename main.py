from collections import defaultdict
from contextlib import asynccontextmanager
import random

from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from database import engine, Base, get_db
from models import ContestResult, User
from rating_math import OpenCodeforcesMath
import models  # registers all models with Base


# ---------------------------------------------------------------------------
# Lifespan
# ---------------------------------------------------------------------------

@asynccontextmanager
async def lifespan(app: FastAPI):
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield
    await engine.dispose()


# ---------------------------------------------------------------------------
# App
# ---------------------------------------------------------------------------

app = FastAPI(
    title="LeetCode Rating Predictor API",
    description=(
        "Predicts LeetCode contest rating changes using a reverse-engineered "
        "O(N·U) frequency-map algorithm with a smoothed f(k) volatility multiplier."
    ),
    version="3.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------------------------------------------------------------------------
# LeetCode GraphQL helpers (called at request time, no import at top-level)
# ---------------------------------------------------------------------------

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

LEADERBOARD_URL = (
    "https://leetcode.com/contest/api/ranking/{slug}/"
    "?pagination={page}&region=global"
)

GQL_PAST_CONTESTS = """
query pastContests($pageNo: Int, $numPerPage: Int) {
    pastContests(pageNo: $pageNo, numPerPage: $numPerPage) {
        data { titleSlug }
    }
}
"""

GQL_USER_HISTORY = """
query userContestRankingHistory($username: String!) {
  userContestRankingHistory(username: $username) {
    attended rating ranking
    contest { title }
  }
}
"""

GQL_USER_CURRENT = """
query userContestRankingInfo($username: String!) {
    userContestRanking(username: $username) {
        rating
        attendedContestsCount
    }
}
"""

DEFAULT_RATING = 1500.0


async def _gql(session, query: str, variables: dict = None) -> dict:
    """Fire a GraphQL POST, return parsed JSON data dict."""
    payload = {"query": query}
    if variables:
        payload["variables"] = variables
    resp = await session.post(GRAPHQL_URL, json=payload, headers=BASE_HEADERS)
    return resp.json().get("data", {})


async def fetch_live_contests(session) -> list[str]:
    """Pull the 6 most recent contest slugs from LeetCode."""
    data = await _gql(session, GQL_PAST_CONTESTS, {"pageNo": 1, "numPerPage": 6})
    return [c["titleSlug"] for c in data.get("pastContests", {}).get("data", [])]


async def fetch_user_history(session, handle: str, contest_slug: str) -> dict | None:
    """
    Look up the user's GraphQL contest history and find their data for
    the given contest. Returns {old_rating, actual_rank, contest_count} or None.
    """
    import gc
    data = await _gql(session, GQL_USER_HISTORY, {"username": handle})
    history = data.get("userContestRankingHistory") or []

    attended = [e for e in history if e.get("attended")]
    del data, history
    gc.collect()

    target_idx = None
    for i, entry in enumerate(attended):
        title = entry.get("contest", {}).get("title", "")
        if contest_slug.lower() in title.lower().replace(" ", "-"):
            target_idx = i
            break

    if target_idx is None:
        return None

    target = attended[target_idx]
    actual_rank = int(target.get("ranking", 0))

    if target_idx == 0:
        old_rating    = DEFAULT_RATING
        contest_count = 0
    else:
        prior         = attended[target_idx - 1]
        old_rating    = float(prior.get("rating", DEFAULT_RATING))
        contest_count = target_idx

    return {
        "old_rating":    old_rating,
        "actual_rank":   actual_rank,
        "contest_count": contest_count,
    }


async def fetch_user_current_rating(session, handle: str) -> tuple[float, int]:
    """Get a user's current rating and contest count (used for very recent contests)."""
    data = await _gql(session, GQL_USER_CURRENT, {"username": handle})
    ranking = data.get("userContestRanking") or {}
    return float(ranking.get("rating") or DEFAULT_RATING), int(ranking.get("attendedContestsCount") or 0)


async def build_live_pool(session, contest_slug: str, max_pages: int = 60) -> dict[int, float]:
    """
    Scrape the first `max_pages` leaderboard pages (1500 users) to build a
    representative rating_counts dict for contests not yet in the DB.
    We scale these 1500 users up to 25,000 so the O(N·U) math works correctly.
    """
    import asyncio
    REAL_SIZE = 25000
    collected: list[float] = []

    for page in range(1, max_pages + 1):
        url = LEADERBOARD_URL.format(slug=contest_slug, page=page)
        for attempt in range(3):
            try:
                resp = await session.get(url, headers={k: v for k, v in BASE_HEADERS.items() if k != "Content-Type"})
                if resp.status_code == 200:
                    data = resp.json()
                    for entry in data.get("total_rank", []):
                        rt = entry.get("old_rating") or entry.get("rating")
                        if rt:
                            collected.append(float(rt))
                    break
                if resp.status_code in (429, 403):
                    await asyncio.sleep(1.5)
            except Exception:
                await asyncio.sleep(0.5)
        await asyncio.sleep(0.25)

    if not collected:
        # Fallback: synthetic Gaussian pool centered at 1500 ± 300
        collected = [random.gauss(1500, 300) for _ in range(1500)]

    scale = REAL_SIZE / len(collected)
    counts: dict[int, float] = defaultdict(float)
    for r in collected:
        counts[round(r)] += scale
    return dict(counts)


# ---------------------------------------------------------------------------
# Pydantic schemas
# ---------------------------------------------------------------------------

class PredictionRequest(BaseModel):
    handle:     str
    contest_id: str


class PredictionResponse(BaseModel):
    handle:               str
    contest_id:           str
    old_rating:           float
    predicted_delta:      float
    predicted_new_rating: float
    actual_rank:          int
    contest_count:        int


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@app.get("/")
async def root():
    return {"message": "LeetCode Rating Predictor API v3.0 running"}


@app.get("/contests", response_model=list[str])
async def get_contests():
    """
    ALWAYS fetches the 6 most recent LeetCode contests live from GraphQL.
    This endpoint is never cached or hardcoded — it reflects real current data.
    """
    from curl_cffi.requests import AsyncSession as CurlSession
    async with CurlSession(impersonate="chrome") as session:
        slugs = await fetch_live_contests(session)
    return slugs


@app.post("/predict", response_model=PredictionResponse)
async def predict_rating(
    request: PredictionRequest,
    db: AsyncSession = Depends(get_db),
):
    """
    Two-path prediction:

    PATH A — DB is populated for this contest:
      Reads the user's actual_rank, old_rating, contest_count directly from our
      PostgreSQL database (fast, accurate — full leaderboard scraped).

    PATH B — Contest not in DB yet:
      Uses the LeetCode GraphQL API to fetch the user's data live, then builds
      a representative pool from the first 60 leaderboard pages (1500 users,
      scaled to 25k). Slightly less accurate but always works for new contests.
    """
    from curl_cffi.requests import AsyncSession as CurlSession
    import asyncio

    # ── PATH A: try DB first ─────────────────────────────────────────────────
    user_stmt = (
        select(
            ContestResult.actual_rank,
            ContestResult.old_rating,
            User.contest_count,
        )
        .join(User, ContestResult.handle == User.handle)
        .where(
            ContestResult.handle     == request.handle,
            ContestResult.contest_id == request.contest_id,
        )
    )
    user_row = (await db.execute(user_stmt)).fetchone()

    if user_row is not None:
        # Fast path — data is in the DB
        actual_rank   = user_row.actual_rank
        old_rating    = user_row.old_rating
        contest_count = user_row.contest_count

        pool_rows = (await db.execute(
            select(ContestResult.old_rating)
            .where(ContestResult.contest_id == request.contest_id)
        )).fetchall()

        REAL_SIZE = 25000
        scale = REAL_SIZE / len(pool_rows)
        rating_counts: dict[int, float] = defaultdict(float)
        for (r,) in pool_rows:
            rating_counts[round(r)] += scale

    else:
        # ── PATH B: Live GraphQL fetch ───────────────────────────────────────
        async with CurlSession(impersonate="chrome") as session:
            # Step 1: Try user's finalized contest history (available ~a few hours after contest)
            user_data = await fetch_user_history(session, request.handle, request.contest_id)

            if user_data is not None:
                actual_rank   = user_data["actual_rank"]
                old_rating    = user_data["old_rating"]
                contest_count = user_data["contest_count"]
            else:
                # Step 2: Results not in history yet (contest very fresh / pending rating publish).
                # Use current rating as old_rating proxy + scan live leaderboard for rank.
                from live_scraper import find_user_rank_live

                cur_rating, cur_count = await fetch_user_current_rating(session, request.handle)

                if cur_rating is None:
                    raise HTTPException(
                        status_code=404,
                        detail=(
                            f"Handle '{request.handle}' not found on LeetCode. "
                            "Check the spelling — it is case-sensitive."
                        ),
                    )

                # Scan leaderboard pages concurrently to locate user's rank
                live_rank = await find_user_rank_live(session, request.contest_id, request.handle)

                if live_rank is None:
                    raise HTTPException(
                        status_code=404,
                        detail=(
                            f"Handle '{request.handle}' was not found on the leaderboard for "
                            f"'{request.contest_id}'. Either the contest hasn't happened yet, "
                            "or the handle is misspelled."
                        ),
                    )

                old_rating    = cur_rating
                contest_count = cur_count
                actual_rank   = live_rank

            # Build pool from first 60 leaderboard pages (~1500 users, scaled to 25k)
            rating_counts = await build_live_pool(session, request.contest_id, max_pages=60)

    # ── Math is identical for both paths ────────────────────────────────────
    raw_delta   = OpenCodeforcesMath.calculate_raw_delta(
        old_rating, actual_rank, dict(rating_counts)
    )
    multiplier  = OpenCodeforcesMath.get_volatility_multiplier(contest_count)
    final_delta = raw_delta * multiplier

    return PredictionResponse(
        handle=request.handle,
        contest_id=request.contest_id,
        old_rating=round(old_rating, 2),
        predicted_delta=round(final_delta, 2),
        predicted_new_rating=round(old_rating + final_delta, 2),
        actual_rank=actual_rank,
        contest_count=contest_count,
    )
