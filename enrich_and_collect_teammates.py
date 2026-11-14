"""Enrich existing datasets with derived columns and collect missing teammate-level data.

1. Enriches:
   - data/ranked_public_matches.csv (+ duration_min, rank_bracket)
   - data/ranked_match_details.csv (+ duration_min, anon_diff, radiant_rank_count, dire_rank_count)
   - data/player_match_sequences.csv (+ prior20_winrate, prior20_n, prior10_winrate,
     minutes_since_prev_match, kda, match_year, rank_bracket)
   - data/player_winrate_summary.csv (+ latest_prior20_wr, pct_quick_requeue_10m)

2. Collects new datasets specifically for the Row 1 & 'Hidden Pool' tests in lol.png:
   - data/teammate_matchups.csv: ~150 recent matches from our 31 focal players with
     non-party teammates' in-match stats (avg KDA, min KDA, avg deaths, avg GPM,
     leavers, avg rank) alongside focal player's prior-20 winrate & entering streak.
   - data/teammate_prior_winrates.csv: Non-party teammate pairs where the teammate also
     has public match history, containing focal_prior20_wr vs teammate_prior20_wr
     strictly BEFORE that match's start_time (controlling for rank & party).
"""

from __future__ import annotations

import os
import time
from typing import Any

import numpy as np
import pandas as pd
import requests

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
BASE_URL = "https://api.opendota.com/api"
SESSION = requests.Session()
SESSION.headers.update({"User-Agent": "Dota2-Matchmaking-Stats-Project/1.0"})


def safe_to_csv(df: pd.DataFrame, path: str) -> str:
    try:
        df.to_csv(path, index=False)
        return path
    except PermissionError:
        base, ext = os.path.splitext(path)
        alt = f"{base}_v2{ext}"
        df.to_csv(alt, index=False)
        print(f"[WARN] {path} locked; wrote to {alt}", flush=True)
        return alt


def assign_rank_bracket(rank_series: pd.Series) -> pd.Series:
    return pd.cut(
        rank_series,
        bins=[-1, 29, 49, 69, 999],
        labels=["Low (10-29)", "Mid (30-49)", "High (50-69)", "Very High (70+)"],
    )


def enrich_existing_datasets() -> pd.DataFrame:
    # 1. ranked_public_matches.csv
    pub_path = os.path.join(DATA_DIR, "ranked_public_matches.csv")
    pub = pd.read_csv(pub_path)
    pub["duration_min"] = (pub["duration"] / 60.0).round(2)
    pub["rank_bracket"] = assign_rank_bracket(pub["avg_rank_tier"])
    safe_to_csv(pub, pub_path)
    print(f"Enriched {pub_path}: {pub.shape}", flush=True)

    # 2. ranked_match_details.csv
    det_path = os.path.join(DATA_DIR, "ranked_match_details.csv")
    det = pd.read_csv(det_path)
    det["duration_min"] = (det["duration"] / 60.0).round(2)
    det["anon_diff"] = det["radiant_anon_count"] - det["dire_anon_count"]
    det["rank_bracket"] = assign_rank_bracket(det["avg_rank_tier"])
    safe_to_csv(det, det_path)
    print(f"Enriched {det_path}: {det.shape}", flush=True)

    # 3. player_match_sequences.csv
    seq_path = os.path.join(DATA_DIR, "player_match_sequences.csv")
    seq = pd.read_csv(seq_path)
    seq = seq.sort_values(["account_id", "start_time"]).reset_index(drop=True)

    # Compute strictly preceding rolling winrates & requeue time gaps per player
    prior20_wr = np.full(len(seq), np.nan)
    prior20_n = np.zeros(len(seq), dtype=int)
    prior10_wr = np.full(len(seq), np.nan)
    gap_min = np.full(len(seq), np.nan)

    for _, idx in seq.groupby("account_id").groups.items():
        idx_arr = np.array(sorted(idx))
        wins = seq.loc[idx_arr, "win"].values.astype(float)
        starts = seq.loc[idx_arr, "start_time"].values.astype(float)
        durs = seq.loc[idx_arr, "duration"].values.astype(float)

        for pos in range(len(idx_arr)):
            row_i = idx_arr[pos]
            w_prev20 = wins[max(0, pos - 20) : pos]
            prior20_n[row_i] = len(w_prev20)
            if len(w_prev20) >= 10:
                prior20_wr[row_i] = round(float(np.mean(w_prev20)), 4)
            w_prev10 = wins[max(0, pos - 10) : pos]
            if len(w_prev10) >= 5:
                prior10_wr[row_i] = round(float(np.mean(w_prev10)), 4)
            if pos > 0:
                end_prev = starts[pos - 1] + durs[pos - 1]
                gap_min[row_i] = round(float((starts[pos] - end_prev) / 60.0), 2)

    seq["prior20_winrate"] = prior20_wr
    seq["prior20_n"] = prior20_n
    seq["prior10_winrate"] = prior10_wr
    seq["minutes_since_prev_match"] = gap_min
    seq["kda"] = ((seq["kills"] + seq["assists"]) / np.maximum(1, seq["deaths"])).round(3)
    seq["match_year"] = pd.to_datetime(seq["start_time"], unit="s").dt.year
    seq["rank_bracket"] = assign_rank_bracket(seq["approx_rank_tier"])
    safe_to_csv(seq, seq_path)
    print(f"Enriched {seq_path}: {seq.shape}", flush=True)

    # 4. Update player_winrate_summary.csv
    sum_path = os.path.join(DATA_DIR, "player_winrate_summary.csv")
    psum = pd.read_csv(sum_path)
    extra = []
    for aid, grp in seq.groupby("account_id"):
        g = grp.sort_values("start_time")
        gaps = g["minutes_since_prev_match"].dropna()
        quick_requeue = float((gaps <= 10.0).mean()) if len(gaps) > 0 else np.nan
        latest_p20 = g["prior20_winrate"].dropna().iloc[-1] if g["prior20_winrate"].notna().any() else np.nan
        extra.append({
            "account_id": int(aid),
            "latest_prior20_wr": latest_p20,
            "pct_quick_requeue_10m": round(quick_requeue, 4) if not np.isnan(quick_requeue) else np.nan,
            "rank_bracket": str(g["rank_bracket"].iloc[0]),
        })
    extra_df = pd.DataFrame(extra)
    for col in ["latest_prior20_wr", "pct_quick_requeue_10m", "rank_bracket"]:
        if col in psum.columns:
            psum.drop(columns=[col], inplace=True)
    psum = psum.merge(extra_df, on="account_id", how="left")
    safe_to_csv(psum, sum_path)
    print(f"Enriched {sum_path}: {psum.shape}", flush=True)

    return seq


def api_get(
    path: str,
    params: dict[str, Any] | None = None,
    sleep_s: float = 1.15,
    timeout_s: int = 22,
    retries: int = 2,
) -> Any:
    url = f"{BASE_URL}{path}"
    for attempt in range(retries):
        time.sleep(sleep_s)
        try:
            resp = SESSION.get(url, params=params, timeout=timeout_s)
            if resp.status_code == 200:
                return resp.json()
            if resp.status_code == 429:
                wait = 15 * (attempt + 1)
                print(f"[429] {path}; sleeping {wait}s...", flush=True)
                time.sleep(wait)
                continue
        except requests.RequestException:
            if attempt + 1 < retries:
                time.sleep(2)
    return None


def select_target_matches(seq: pd.DataFrame, per_player: int = 5) -> pd.DataFrame:
    """Pick up to 5 recent matches per player (from last 30 games) spanning low/mid/high prior20_wr."""
    chosen_rows = []
    for _, grp in seq.groupby("account_id"):
        recent = grp.sort_values("start_time").tail(30)
        recent = recent[recent["prior20_n"] == 20]
        if len(recent) == 0:
            continue
        sorted_r = recent.sort_values("prior20_winrate")
        if len(sorted_r) <= per_player:
            chosen_rows.append(sorted_r)
        else:
            indices = np.linspace(0, len(sorted_r) - 1, per_player, dtype=int)
            chosen_rows.append(sorted_r.iloc[indices])
    return pd.concat(chosen_rows, ignore_index=True)


def collect_teammate_data(target_df: pd.DataFrame) -> None:
    matchups_path = os.path.join(DATA_DIR, "teammate_matchups.csv")
    pairs_path = os.path.join(DATA_DIR, "teammate_prior_winrates.csv")

    matchup_rows: list[dict[str, Any]] = []
    teammate_checks: list[dict[str, Any]] = []

    print(f"Fetching match details for {len(target_df)} focal player matches...", flush=True)
    for idx, row in target_df.iterrows():
        mid = int(row["match_id"])
        focal_aid = int(row["account_id"])
        m = api_get(f"/matches/{mid}", sleep_s=1.1, timeout_s=20, retries=2)
        if not m or "players" not in m or len(m["players"]) != 10:
            continue

        players = m["players"]
        focal_p = next((p for p in players if p.get("account_id") == focal_aid), None)
        if focal_p is None:
            # Fallback by slot
            focal_slot = int(row["player_slot"])
            focal_p = next((p for p in players if p.get("player_slot") == focal_slot), None)
        if focal_p is None:
            continue

        focal_is_rad = int(focal_p.get("player_slot", 0) < 128)
        focal_party_id = focal_p.get("party_id")
        focal_party_size = focal_p.get("party_size") or 1

        all_teammates = [
            p for p in players
            if int(p.get("player_slot", 0) < 128) == focal_is_rad
            and p.get("player_slot") != focal_p.get("player_slot")
        ]
        opponents = [
            p for p in players
            if int(p.get("player_slot", 0) < 128) != focal_is_rad
        ]

        # Separate non-party teammates (matched by Valve, NOT queued together as friends)
        if focal_party_id is not None:
            nonparty_mates = [p for p in all_teammates if p.get("party_id") != focal_party_id]
        else:
            nonparty_mates = all_teammates

        if len(nonparty_mates) == 0:
            continue  # 5-stack party: no matched teammates to test matchmaker on

        def p_kda(p: dict[str, Any]) -> float:
            return float((p.get("kills", 0) + p.get("assists", 0)) / max(1, p.get("deaths", 0)))

        mate_kdas = [p_kda(p) for p in nonparty_mates]
        mate_deaths = [p.get("deaths", 0) for p in nonparty_mates]
        mate_gpms = [p.get("gold_per_min", 0) for p in nonparty_mates if p.get("gold_per_min") is not None]
        mate_ranks = [p["rank_tier"] for p in nonparty_mates if p.get("rank_tier") is not None]
        mate_leavers = sum(1 for p in nonparty_mates if (p.get("leaver_status") or 0) >= 2)

        opp_kdas = [p_kda(p) for p in opponents]
        opp_gpms = [p.get("gold_per_min", 0) for p in opponents if p.get("gold_per_min") is not None]
        opp_ranks = [p["rank_tier"] for p in opponents if p.get("rank_tier") is not None]
        opp_leavers = sum(1 for p in opponents if (p.get("leaver_status") or 0) >= 2)

        all_ranks = [p["rank_tier"] for p in players if p.get("rank_tier") is not None]
        match_avg_rank = float(np.mean(all_ranks)) if all_ranks else np.nan

        matchup_rows.append({
            "match_id": mid,
            "start_time": int(row["start_time"]),
            "duration_min": round(float(row["duration"]) / 60.0, 2),
            "focal_account_id": focal_aid,
            "focal_rank_tier": int(row["approx_rank_tier"]),
            "match_avg_rank_tier": round(match_avg_rank, 2) if not np.isnan(match_avg_rank) else np.nan,
            "rank_bracket": str(row["rank_bracket"]),
            "focal_is_radiant": focal_is_rad,
            "focal_win": int(row["win"]),
            "focal_prior20_wr": float(row["prior20_winrate"]),
            "focal_prior10_wr": float(row["prior10_winrate"]) if pd.notna(row["prior10_winrate"]) else np.nan,
            "focal_entering_streak": int(row["entering_streak"]),
            "focal_kda": float(row["kda"]),
            "focal_party_size": int(focal_party_size),
            "n_nonparty_teammates": len(nonparty_mates),
            "teammate_avg_kda": round(float(np.mean(mate_kdas)), 3),
            "teammate_min_kda": round(float(np.min(mate_kdas)), 3),
            "teammate_avg_deaths": round(float(np.mean(mate_deaths)), 2),
            "teammate_max_deaths": int(np.max(mate_deaths)),
            "teammate_avg_gpm": round(float(np.mean(mate_gpms)), 1) if mate_gpms else np.nan,
            "teammate_leavers": mate_leavers,
            "teammate_avg_rank": round(float(np.mean(mate_ranks)), 2) if mate_ranks else np.nan,
            "opp_avg_kda": round(float(np.mean(opp_kdas)), 3),
            "opp_avg_gpm": round(float(np.mean(opp_gpms)), 1) if opp_gpms else np.nan,
            "opp_leavers": opp_leavers,
            "opp_avg_rank": round(float(np.mean(opp_ranks)), 2) if opp_ranks else np.nan,
        })

        # Queue up non-party teammates with non-null account_id for prior-20 WR check
        for p in nonparty_mates:
            tid = p.get("account_id")
            if tid and tid != focal_aid:
                teammate_checks.append({
                    "match_id": mid,
                    "start_time": int(row["start_time"]),
                    "focal_account_id": focal_aid,
                    "focal_rank_tier": int(row["approx_rank_tier"]),
                    "match_avg_rank_tier": round(match_avg_rank, 2) if not np.isnan(match_avg_rank) else np.nan,
                    "rank_bracket": str(row["rank_bracket"]),
                    "focal_prior20_wr": float(row["prior20_winrate"]),
                    "focal_entering_streak": int(row["entering_streak"]),
                    "focal_win": int(row["win"]),
                    "teammate_account_id": int(tid),
                    "teammate_rank_tier": p.get("rank_tier"),
                    "teammate_match_kda": round(p_kda(p), 3),
                    "teammate_match_deaths": int(p.get("deaths", 0)),
                    "teammate_match_gpm": p.get("gold_per_min"),
                    "teammate_leaver_status": int(p.get("leaver_status") or 0),
                })

        if len(matchup_rows) % 20 == 0:
            safe_to_csv(pd.DataFrame(matchup_rows), matchups_path)
            print(f"  Saved {len(matchup_rows)} teammate_matchups rows...", flush=True)

    matchups_df = pd.DataFrame(matchup_rows)
    safe_to_csv(matchups_df, matchups_path)
    print(f"Done teammate_matchups.csv: {matchups_df.shape}", flush=True)

    # Step B: Check up to 90 unique non-party teammates (stratified/shuffled across rank brackets)
    # Cache by teammate_account_id in case same teammate appears twice
    rng = np.random.default_rng(42)
    if teammate_checks:
        order = rng.permutation(len(teammate_checks))
        teammate_checks = [teammate_checks[i] for i in order]

    pair_rows: list[dict[str, Any]] = []
    hist_cache: dict[int, list[dict[str, Any]] | None] = {}
    max_unique_checks = 90
    checked_unique = 0

    print(f"Querying prior-20 ranked histories for up to {max_unique_checks} non-party teammates...", flush=True)
    for tc in teammate_checks:
        tid = tc["teammate_account_id"]
        if tid not in hist_cache:
            if checked_unique >= max_unique_checks:
                continue
            checked_unique += 1
            hist = api_get(
                f"/players/{tid}/matches",
                params={"lobby_type": 7, "game_mode": 22, "limit": 100},
                sleep_s=1.15,
                timeout_s=24,
                retries=1,
            )
            hist_cache[tid] = hist if isinstance(hist, list) else None
            if checked_unique % 15 == 0:
                print(f"  Checked {checked_unique}/{max_unique_checks} teammates (public pairs so far={len(pair_rows)})", flush=True)

        hist = hist_cache[tid]
        if not hist:
            continue

        # Filter strictly BEFORE this match's start_time (avoid outcome leakage!)
        m_start = tc["start_time"]
        prior_games = [
            g for g in hist
            if (g.get("start_time") or 0) < m_start
            and (g.get("duration") or 0) > 600
            and g.get("radiant_win") is not None
        ]
        if len(prior_games) < 10:
            continue

        prior_games.sort(key=lambda x: x["start_time"])
        last20 = prior_games[-20:]
        wins20 = [
            int(
                ((g.get("player_slot") or 0) < 128 and bool(g["radiant_win"]))
                or ((g.get("player_slot") or 0) >= 128 and not bool(g["radiant_win"]))
            )
            for g in last20
        ]
        tc_out = dict(tc)
        tc_out["teammate_prior_n"] = len(wins20)
        tc_out["teammate_prior20_wr"] = round(float(np.mean(wins20)), 4)
        pair_rows.append(tc_out)
        safe_to_csv(pd.DataFrame(pair_rows), pairs_path)
        print(
            f"  +Pair #{len(pair_rows)}: focal_wr={tc['focal_prior20_wr']:.2f} vs "
            f"mate_wr={tc_out['teammate_prior20_wr']:.2f} (n={len(wins20)}, rank={tc['rank_bracket']})",
            flush=True,
        )

    pairs_df = pd.DataFrame(pair_rows)
    safe_to_csv(pairs_df, pairs_path)
    print(f"Done teammate_prior_winrates.csv: {pairs_df.shape}", flush=True)


def main() -> None:
    seq = enrich_existing_datasets()
    target_df = select_target_matches(seq, per_player=5)
    collect_teammate_data(target_df)
    print("All enrichment and teammate collection complete!", flush=True)


if __name__ == "__main__":
    main()
