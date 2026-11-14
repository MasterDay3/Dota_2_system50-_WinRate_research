"""Quick 3-minute boost to bring teammate_prior_winrates.csv above n=35-40 pairs.

Fetches remaining matches from teammate_matchups.csv (not yet scanned in the
previous 92-match pass) plus extra recent Mid/High matches from player_match_sequences.csv,
then checks unique non-party teammates concurrently at a safe 1.25s pace (no 429 storms).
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
    def __init__(self, min_interval_s: float = 1.25) -> None:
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


LIMITER = RateLimiter(min_interval_s=1.25)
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
    timeout_s: int = 26,
    retries: int = 3,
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
                LIMITER.backoff(16.0)
                continue
            return None  # non-429 HTTP error -> skip fast
        except requests.RequestException:
            return None  # timeout -> skip fast instead of stalling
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
    mu_df = pd.read_csv(os.path.join(DATA_DIR, "teammate_matchups.csv"))
    seq_df = pd.read_csv(os.path.join(DATA_DIR, "player_match_sequences.csv"))
    pairs_path = os.path.join(DATA_DIR, "teammate_prior_winrates.csv")
    existing_pairs = pd.read_csv(pairs_path)
    seen_tids = set(existing_pairs["teammate_account_id"].astype(int).tolist())

    # Identify the 49 matches in teammate_matchups.csv NOT in the 3-per-player set from fast_teammate_pairs.py
    chosen_92 = []
    for _, grp in mu_df.groupby("focal_account_id"):
        g = grp.sort_values("focal_prior20_wr")
        if len(g) <= 3:
            chosen_92.append(g)
        else:
            chosen_92.append(g.iloc[np.linspace(0, len(g) - 1, 3, dtype=int)])
    already_mids = set(pd.concat(chosen_92)["match_id"].astype(int).tolist())
    rem_mu = mu_df[~mu_df["match_id"].isin(already_mids)].copy()

    # Also grab 20 extra recent matches from Mid/High players in player_match_sequences.csv
    extra_rows = []
    all_mu_mids = set(mu_df["match_id"].astype(int).tolist())
    for _, grp in seq_df[seq_df["approx_rank_tier"] >= 30].groupby("account_id"):
        recent = grp.sort_values("start_time").tail(20)
        recent = recent[(recent["prior20_n"] == 20) & (~recent["match_id"].isin(all_mu_mids))]
        for _, r in recent.head(2).iterrows():
            extra_rows.append({
                "match_id": int(r["match_id"]),
                "start_time": int(r["start_time"]),
                "focal_account_id": int(r["account_id"]),
                "focal_rank_tier": int(r["approx_rank_tier"]),
                "match_avg_rank_tier": np.nan,
                "rank_bracket": str(r["rank_bracket"]),
                "focal_prior20_wr": float(r["prior20_winrate"]),
                "focal_entering_streak": int(r["entering_streak"]),
                "focal_win": int(r["win"]),
                "focal_is_radiant": int(r["is_radiant"]),
            })

    target_df = pd.concat([rem_mu, pd.DataFrame(extra_rows)], ignore_index=True).drop_duplicates(subset=["match_id"])
    print(f"Fetching {len(target_df)} additional matches (current pairs={len(existing_pairs)})...", flush=True)

    teammate_checks: list[dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=6) as pool:
        fut_map = {
            pool.submit(api_get_paced, f"/matches/{int(row['match_id'])}", None, 20, 3): row
            for _, row in target_df.iterrows()
        }
        for fut in as_completed(fut_map):
            row = fut_map[fut]
            m = fut.result()
            if not m or "players" not in m:
                continue
            focal_aid = int(row["focal_account_id"])
            focal_is_rad = int(row["focal_is_radiant"])
            focal_p = next((p for p in m["players"] if p.get("account_id") == focal_aid), None)
            focal_party_id = focal_p.get("party_id") if focal_p else None
            ranks = [p["rank_tier"] for p in m["players"] if p.get("rank_tier") is not None]
            avg_rt = round(float(np.mean(ranks)), 2) if ranks else row["match_avg_rank_tier"]

            for p in m["players"]:
                p_is_rad = int((p.get("player_slot") or 0) < 128)
                tid = p.get("account_id")
                if p_is_rad != focal_is_rad or not tid or tid == focal_aid:
                    continue
                if focal_party_id is not None and p.get("party_id") == focal_party_id:
                    continue
                if int(tid) in seen_tids:
                    continue
                seen_tids.add(int(tid))
                teammate_checks.append({
                    "match_id": int(row["match_id"]),
                    "start_time": int(row["start_time"]),
                    "focal_account_id": focal_aid,
                    "focal_rank_tier": int(row["focal_rank_tier"]),
                    "match_avg_rank_tier": avg_rt,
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

    rng = np.random.default_rng(99)
    if teammate_checks:
        perm = rng.permutation(len(teammate_checks))
        teammate_checks = [teammate_checks[i] for i in perm[:130]]

    print(f"Checking {len(teammate_checks)} new unique teammates across 16 workers...", flush=True)
    new_pairs: list[dict[str, Any]] = []
    save_lock = threading.Lock()
    stop_flag = threading.Event()

    def fetch_teammate(tc: dict[str, Any]) -> dict[str, Any] | None:
        if stop_flag.is_set():
            return None
        tid = tc["teammate_account_id"]
        hist = api_get_paced(
            f"/players/{tid}/matches",
            params={"lobby_type": 7, "game_mode": 22, "limit": 100},
            timeout_s=26,
            retries=2,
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

    with ThreadPoolExecutor(max_workers=16) as pool:
        futs = [pool.submit(fetch_teammate, tc) for tc in teammate_checks]
        for idx, fut in enumerate(as_completed(futs), start=1):
            res = fut.result()
            if res is not None:
                with save_lock:
                    new_pairs.append(res)
                    all_df = pd.concat([existing_pairs, pd.DataFrame(new_pairs)], ignore_index=True)
                    all_df.drop_duplicates(subset=["match_id", "teammate_account_id"], inplace=True)
                    safe_to_csv(all_df, pairs_path)
                    print(
                        f"  +Pair #{len(all_df)} [{idx}/{len(teammate_checks)}]: focal={res['focal_prior20_wr']:.2f} "
                        f"vs mate={res['teammate_prior20_wr']:.2f} ({res['rank_bracket']})",
                        flush=True,
                    )
                    if len(all_df) >= 42:
                        stop_flag.set()

    final_df = pd.concat([existing_pairs, pd.DataFrame(new_pairs)], ignore_index=True)
    final_df.drop_duplicates(subset=["match_id", "teammate_account_id"], inplace=True)
    safe_to_csv(final_df, pairs_path)
    print(f"Boost done! Total teammate_prior_winrates.csv rows: {len(final_df)}", flush=True)


if __name__ == "__main__":
    main()
