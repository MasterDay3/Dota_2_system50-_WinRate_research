"""Fast concurrent collector for teammate_prior_winrates.csv.

Overlaps OpenDota DB latency across concurrent threads while strictly respecting
OpenDota's 60 req/min rate limit via a thread-safe global pacer (~1.1s/request).
Preserves existing pairs in data/teammate_prior_winrates.csv.
"""

from __future__ import annotations

import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any

import numpy as np
import pandas as pd
import requests

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
BASE_URL = "https://api.opendota.com/api"


class RateLimiter:
    """Thread-safe global rate limiter with 429 backoff."""

    def __init__(self, min_interval_s: float = 1.1) -> None:
        self._lock = threading.Lock()
        self._min_interval = min_interval_s
        self._next_allowed = 0.0

    def wait_slot(self) -> None:
        with self._lock:
            now = time.monotonic()
            if now < self._next_allowed:
                sleep_for = self._next_allowed - now
                self._next_allowed += self._min_interval
            else:
                sleep_for = 0.0
                self._next_allowed = now + self._min_interval
        if sleep_for > 0:
            time.sleep(sleep_for)

    def backoff(self, seconds: float = 16.0) -> None:
        with self._lock:
            target = time.monotonic() + seconds
            if target > self._next_allowed:
                self._next_allowed = target


LIMITER = RateLimiter(min_interval_s=1.1)
THREAD_LOCAL = threading.local()


def get_session() -> requests.Session:
    if not hasattr(THREAD_LOCAL, "session"):
        s = requests.Session()
        s.headers.update({"User-Agent": "Dota2-Matchmaking-Stats-Project/1.0"})
        THREAD_LOCAL.session = s
    return THREAD_LOCAL.session


def api_get_paced(
    path: str,
    params: dict[str, Any] | None = None,
    timeout_s: int = 28,
    retries: int = 2,
) -> Any:
    url = f"{BASE_URL}{path}"
    sess = get_session()
    for attempt in range(retries):
        LIMITER.wait_slot()
        try:
            resp = sess.get(url, params=params, timeout=timeout_s)
            if resp.status_code == 200:
                return resp.json()
            if resp.status_code == 429:
                print(f"[429] {path}; global pause 16s...", flush=True)
                LIMITER.backoff(16.0)
                continue
        except requests.RequestException:
            if attempt + 1 < retries:
                time.sleep(1.5)
    return None


def safe_to_csv(df: pd.DataFrame, path: str) -> str:
    try:
        df.to_csv(path, index=False)
        return path
    except PermissionError:
        base, ext = os.path.splitext(path)
        alt = f"{base}_v2{ext}"
        df.to_csv(alt, index=False)
        return alt


def p_kda(p: dict[str, Any]) -> float:
    return float((p.get("kills", 0) + p.get("assists", 0)) / max(1, p.get("deaths", 0)))


def main() -> None:
    matchups_path = os.path.join(DATA_DIR, "teammate_matchups.csv")
    pairs_path = os.path.join(DATA_DIR, "teammate_prior_winrates.csv")

    mu_df = pd.read_csv(matchups_path)
    existing_pairs = pd.read_csv(pairs_path) if os.path.exists(pairs_path) else pd.DataFrame()
    existing_keys = set()
    if not existing_pairs.empty:
        existing_keys = set(
            zip(existing_pairs["match_id"].astype(int), existing_pairs["teammate_account_id"].astype(int))
        )
    print(f"Loaded {len(mu_df)} matchups; existing pairs={len(existing_pairs)}", flush=True)

    # Pick up to 3 matches per focal player (lowest, median, highest focal_prior20_wr) -> ~85 matches
    chosen_list = []
    for _, grp in mu_df.groupby("focal_account_id"):
        g = grp.sort_values("focal_prior20_wr")
        if len(g) <= 3:
            chosen_list.append(g)
        else:
            idx = np.linspace(0, len(g) - 1, 3, dtype=int)
            chosen_list.append(g.iloc[idx])
    target_df = pd.concat(chosen_list, ignore_index=True).drop_duplicates(subset=["match_id"])
    print(f"Fetching /matches/{{id}} concurrently for {len(target_df)} stratified matches...", flush=True)

    teammate_checks: list[dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=8) as pool:
        fut_map = {
            pool.submit(api_get_paced, f"/matches/{int(row['match_id'])}", None, 20, 2): row
            for _, row in target_df.iterrows()
        }
        done_cnt = 0
        for fut in as_completed(fut_map):
            done_cnt += 1
            row = fut_map[fut]
            m = fut.result()
            if not m or "players" not in m:
                continue
            focal_aid = int(row["focal_account_id"])
            focal_is_rad = int(row["focal_is_radiant"])
            focal_p = next((p for p in m["players"] if p.get("account_id") == focal_aid), None)
            focal_party_id = focal_p.get("party_id") if focal_p else None

            for p in m["players"]:
                p_is_rad = int((p.get("player_slot") or 0) < 128)
                tid = p.get("account_id")
                if p_is_rad != focal_is_rad or not tid or tid == focal_aid:
                    continue
                if focal_party_id is not None and p.get("party_id") == focal_party_id:
                    continue
                if (int(row["match_id"]), int(tid)) in existing_keys:
                    continue
                teammate_checks.append({
                    "match_id": int(row["match_id"]),
                    "start_time": int(row["start_time"]),
                    "focal_account_id": focal_aid,
                    "focal_rank_tier": int(row["focal_rank_tier"]),
                    "match_avg_rank_tier": row["match_avg_rank_tier"],
                    "rank_bracket": str(row["rank_bracket"]),
                    "focal_prior20_wr": float(row["focal_prior20_wr"]),
                    "focal_entering_streak": int(row["focal_entering_streak"]),
                    "focal_win": int(row["focal_win"]),
                    "teammate_account_id": int(tid),
                    "teammate_rank_tier": p.get("rank_tier"),
                    "teammate_match_kda": round(p_kda(p), 3),
                    "teammate_match_deaths": int(p.get("deaths", 0)),
                    "teammate_match_gpm": p.get("gold_per_min"),
                    "teammate_leaver_status": int(p.get("leaver_status") or 0),
                })
            if done_cnt % 25 == 0 or done_cnt == len(target_df):
                print(f"  Matches fetched: {done_cnt}/{len(target_df)} -> {len(teammate_checks)} non-party teammates queued", flush=True)

    # Deduplicate by teammate_account_id to maximize distinct players & shuffle across rank brackets
    seen_tids: set[int] = set()
    unique_checks: list[dict[str, Any]] = []
    rng = np.random.default_rng(77)
    perm = rng.permutation(len(teammate_checks))
    for i in perm:
        tc = teammate_checks[i]
        tid = tc["teammate_account_id"]
        if tid not in seen_tids:
            seen_tids.add(tid)
            unique_checks.append(tc)

    max_checks = min(150, len(unique_checks))
    unique_checks = unique_checks[:max_checks]
    print(f"Querying {max_checks} unique teammates concurrently across 18 workers (~3 min)...", flush=True)

    new_pairs: list[dict[str, Any]] = []
    save_lock = threading.Lock()

    def fetch_teammate(tc: dict[str, Any]) -> dict[str, Any] | None:
        tid = tc["teammate_account_id"]
        hist = api_get_paced(
            f"/players/{tid}/matches",
            params={"lobby_type": 7, "game_mode": 22, "limit": 100},
            timeout_s=28,
            retries=1,
        )
        if not isinstance(hist, list) or not hist:
            return None
        m_start = tc["start_time"]
        prior_games = [
            g for g in hist
            if (g.get("start_time") or 0) < m_start
            and (g.get("duration") or 0) > 600
            and g.get("radiant_win") is not None
        ]
        if len(prior_games) < 10:
            return None
        prior_games.sort(key=lambda x: x["start_time"])
        last20 = prior_games[-20:]
        wins20 = [
            int(
                ((g.get("player_slot") or 0) < 128 and bool(g["radiant_win"]))
                or ((g.get("player_slot") or 0) >= 128 and not bool(g["radiant_win"]))
            )
            for g in last20
        ]
        out = dict(tc)
        out["teammate_prior_n"] = len(wins20)
        out["teammate_prior20_wr"] = round(float(np.mean(wins20)), 4)
        return out

    with ThreadPoolExecutor(max_workers=18) as pool:
        futs = [pool.submit(fetch_teammate, tc) for tc in unique_checks]
        checked = 0
        for fut in as_completed(futs):
            checked += 1
            res = fut.result()
            if res is not None:
                with save_lock:
                    new_pairs.append(res)
                    all_df = pd.concat([existing_pairs, pd.DataFrame(new_pairs)], ignore_index=True)
                    all_df.drop_duplicates(subset=["match_id", "teammate_account_id"], inplace=True)
                    safe_to_csv(all_df, pairs_path)
                    print(
                        f"  +Pair #{len(all_df)} [{checked}/{max_checks}]: focal={res['focal_prior20_wr']:.2f} "
                        f"vs mate={res['teammate_prior20_wr']:.2f} (n={res['teammate_prior_n']}, {res['rank_bracket']})",
                        flush=True,
                    )
            elif checked % 25 == 0:
                print(f"  Progress: {checked}/{max_checks} teammates checked...", flush=True)

    final_df = pd.concat([existing_pairs, pd.DataFrame(new_pairs)], ignore_index=True)
    if not final_df.empty:
        final_df.drop_duplicates(subset=["match_id", "teammate_account_id"], inplace=True)
        safe_to_csv(final_df, pairs_path)
    print(f"Done! Final teammate_prior_winrates.csv shape: {final_df.shape}", flush=True)


if __name__ == "__main__":
    main()
