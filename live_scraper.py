import asyncio
import logging
from typing import Optional, Tuple
from curl_cffi.requests import AsyncSession

log = logging.getLogger(__name__)

GRAPHQL_URL = "https://leetcode.com/graphql/"
LEADERBOARD_URL = "https://leetcode.com/contest/api/ranking/{contest_slug}/?pagination={page}&region=global"
BASE_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Referer": "https://leetcode.com/contest/",
}

async def get_live_pending_contests(session: AsyncSession) -> list[str]:
    """Fetch the latest contests from GraphQL."""
    query = """
    query pastContests($pageNo: Int, $numPerPage: Int) {
        pastContests(pageNo: $pageNo, numPerPage: $numPerPage) {
            data { titleSlug }
        }
    }
    """
    resp = await session.post(
        GRAPHQL_URL,
        json={"query": query, "variables": {"pageNo": 1, "numPerPage": 15}},
        headers=BASE_HEADERS
    )
    data = resp.json()
    slugs = [c["titleSlug"] for c in data.get("data", {}).get("pastContests", {}).get("data", [])]
    return slugs

async def get_user_current_rating(session: AsyncSession, handle: str) -> Tuple[Optional[float], int]:
    """Get user's current exact rating and contest count. Used as the old_rating for a pending contest."""
    query = """
    query userContestRankingInfo($username: String!) {
        userContestRanking(username: $username) {
            rating
            attendedContestsCount
        }
    }
    """
    resp = await session.post(
        GRAPHQL_URL,
        json={"query": query, "variables": {"username": handle}},
        headers=BASE_HEADERS
    )
    data = resp.json()
    ranking = data.get("data", {}).get("userContestRanking")
    if not ranking:
        return None, 0
    return ranking.get("rating"), ranking.get("attendedContestsCount", 0)

async def _fetch_page(session: AsyncSession, contest_slug: str, page: int, handle: str) -> Optional[int]:
    """Fetch a single leaderboard page and search for the handle."""
    url = LEADERBOARD_URL.format(contest_slug=contest_slug, page=page)
    for retry in range(3):
        try:
            resp = await session.get(url, headers=BASE_HEADERS)
            if resp.status_code == 429:
                await asyncio.sleep(1)
                continue
            data = resp.json()
            if not data:
                return None
            ranks = data.get("total_rank", [])
            for user in ranks:
                uname = user.get("username", "").lower()
                uslug = user.get("user_slug", "").lower()
                h_low = handle.lower()
                if uname == h_low or uslug == h_low:
                    return user.get("rank")
            return None
        except Exception:
            await asyncio.sleep(0.5)
    return None

async def find_user_rank_live(session: AsyncSession, contest_slug: str, handle: str) -> Optional[int]:
    """
    Concurrently scour the leaderboard pages until the user is found.
    To avoid 429s, we scan in batches of 10 pages.
    """
    # 1. Get total pages by fetching page 1
    url = LEADERBOARD_URL.format(contest_slug=contest_slug, page=1)
    resp = await session.get(url, headers=BASE_HEADERS)
    if resp.status_code != 200:
        return None
    data = resp.json()
    user_num = data.get("user_num", 0)
    if user_num == 0:
        return None
    
    total_pages = (user_num // 25) + 1
    
    # Check if they are on page 1 already
    for user in data.get("total_rank", []):
        uname = user.get("username", "").lower()
        uslug = user.get("user_slug", "").lower()
        h_low = handle.lower()
        if uname == h_low or uslug == h_low:
            return user.get("rank")
            
    # Scan remaining pages in batches
    BATCH_SIZE = 15
    for start_page in range(2, total_pages + 1, BATCH_SIZE):
        batch = range(start_page, min(start_page + BATCH_SIZE, total_pages + 1))
        tasks = [_fetch_page(session, contest_slug, p, handle) for p in batch]
        results = await asyncio.gather(*tasks, return_exceptions=True)
        
        for r in results:
            if isinstance(r, int):
                return r  # Found them!
                
        # Optional: tiny sleep between batches to preserve rate limit
        await asyncio.sleep(0.2)
        
    return None
