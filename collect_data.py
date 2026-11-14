"""Collect real Dota 2 ranked matchmaking datasets from the OpenDota API.

Produces three CSV files in ./data/:
1. ranked_public_matches.csv: 5,000 recent Ranked All Pick matches from OpenDota Explorer.
2. ranked_match_details.csv: Stratified sample of ~120 matches with rank dispersion, party sizes, and leavers.
3. player_match_sequences.csv: Longitudinal ranked match sequences (>=100 games each) for ~25 public players.
"""

from __future__ import annotations

import os
import time
from typing import Any

import numpy as np
import pandas as pd
import requests

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
BASE_URL = "https://api.opendota.com/api"
SESSION = requests.Session()
SESSION.headers.update({"User-Agent": "Dota2-Matchmaking-Stats-Project/1.0"})


def api_get(path: str, params: dict[str, Any] | None = None, sleep_s: float = 1.15) -> Any:
    """Perform a rate-limited GET request to OpenDota with 429/5xx retry."""
    url = f"{BASE_URL}{path}"
    for attempt in range(5):
        time.sleep(sleep_s)
        try:
            resp = SESSION.get(url, params=params, timeout=30)
            if resp.status_code == 200:
                return resp.json()
            if resp.status_code == 429:
                wait = 15 * (attempt + 1)
                print(f"[429] Rate limited on {path}; sleeping {wait}s...", flush=True)
                time.sleep(wait)
                continue
            print(f"[{resp.status_code}] Error on {path}; retrying...", flush=True)
            time.sleep(3 * (attempt + 1))
        except requests.RequestException as exc:
            print(f"[EXC] {path}: {exc}; retrying...", flush=True)
            time.sleep(3 * (attempt + 1))
    return None


def fetch_public_matches(limit: int = 5000) -> pd.DataFrame:
    """Fetch recent Ranked All Pick matches via OpenDota SQL Explorer."""
    sql = (
        "SELECT match_id, radiant_win, duration, start_time, lobby_type, "
        "game_mode, avg_rank_tier, num_rank_tier, cluster "
        "FROM public_matches "
        "WHERE lobby_type = 7 AND game_mode = 22 AND duration > 600 "
        "AND avg_rank_tier IS NOT NULL "
        f"ORDER BY start_time DESC LIMIT {limit}"
    )
    print(f"Fetching {limit} ranked matches from OpenDota /explorer...", flush=True)
    res = api_get("/explorer", params={"sql": sql}, sleep_s=0.5)
    if not res or res.get("err"):
        raise RuntimeError(f"Explorer query failed: {res}")
    df = pd.DataFrame(res["rows"])
    df["radiant_win"] = df["radiant_win"].astype(bool)
    out_path = os.path.join(DATA_DIR, "ranked_public_matches.csv")
    df.to_csv(out_path, index=False)
    print(f"Saved {len(df)} rows to {out_path}", flush=True)
    return df


def stratify_match_ids(df: pd.DataFrame, per_bracket: int = 30) -> list[int]:
    """Select a stratified sample of match IDs across 4 rank brackets."""
    brackets = [
        ("low", 10, 29),       # Herald / Guardian
        ("mid", 30, 49),       # Crusader / Archon
        ("high", 50, 69),      # Legend / Ancient
        ("very_high", 70, 89), # Divine / Immortal
    ]
    selected: list[int] = []
    for name, lo, hi in brackets:
        sub = df[(df["avg_rank_tier"] >= lo) & (df["avg_rank_tier"] <= hi)]
        n = min(per_bracket, len(sub))
        if n > 0:
            sampled = sub.sample(n=n, random_state=42)["match_id"].tolist()
            selected.extend(sampled)
        print(f"Stratified bracket '{name}' ({lo}-{hi}): {n} matches", flush=True)
    return selected


def fetch_match_details(match_ids: list[int]) -> tuple[pd.DataFrame, list[tuple[int, int]]]:
    """Fetch full match details and return summary DataFrame + candidate (account_id, avg_rank_tier)."""
    rows: list[dict[str, Any]] = []
    candidates: list[tuple[int, int]] = []
    seen_accounts: set[int] = set()

    for idx, mid in enumerate(match_ids, start=1):
        m = api_get(f"/matches/{mid}", sleep_s=1.15)
        if not m or "players" not in m or len(m["players"]) != 10:
            continue

        players = m["players"]
        rad = [p for p in players if p.get("player_slot", 0) < 128]
        dire = [p for p in players if p.get("player_slot", 0) >= 128]
        if len(rad) != 5 or len(dire) != 5:
            continue

        rad_ranks = [p["rank_tier"] for p in rad if p.get("rank_tier") is not None]
        dire_ranks = [p["rank_tier"] for p in dire if p.get("rank_tier") is not None]
        all_ranks = rad_ranks + dire_ranks
        avg_rank = float(np.mean(all_ranks)) if all_ranks else np.nan

        rad_parties = [p.get("party_size") or 1 for p in rad]
        dire_parties = [p.get("party_size") or 1 for p in dire]

        rad_leavers = sum(1 for p in rad if (p.get("leaver_status") or 0) >= 2)
        dire_leavers = sum(1 for p in dire if (p.get("leaver_status") or 0) >= 2)

        rad_anon = sum(1 for p in rad if p.get("account_id") is None)
        dire_anon = sum(1 for p in dire if p.get("account_id") is None)

        rows.append({
            "match_id": m.get("match_id"),
            "radiant_win": bool(m.get("radiant_win")),
            "duration": m.get("duration"),
            "start_time": m.get("start_time"),
            "cluster": m.get("cluster"),
            "lobby_type": m.get("lobby_type"),
            "game_mode": m.get("game_mode"),
            "avg_rank_tier": avg_rank,
            "radiant_avg_rank": float(np.mean(rad_ranks)) if rad_ranks else np.nan,
            "dire_avg_rank": float(np.mean(dire_ranks)) if dire_ranks else np.nan,
            "rank_diff": (
                float(np.mean(rad_ranks)) - float(np.mean(dire_ranks))
                if rad_ranks and dire_ranks
                else np.nan
            ),
            "radiant_rank_std": float(np.std(rad_ranks)) if len(rad_ranks) > 1 else np.nan,
            "dire_rank_std": float(np.std(dire_ranks)) if len(dire_ranks) > 1 else np.nan,
            "radiant_max_party": max(rad_parties),
            "dire_max_party": max(dire_parties),
            "party_imbalance": max(rad_parties) - max(dire_parties),
            "radiant_leavers": rad_leavers,
            "dire_leavers": dire_leavers,
            "any_leaver": int((rad_leavers + dire_leavers) > 0),
            "radiant_anon_count": rad_anon,
            "dire_anon_count": dire_anon,
            "radiant_score": m.get("radiant_score"),
            "dire_score": m.get("dire_score"),
        })

        for p in players:
            aid = p.get("account_id")
            if aid and aid not in seen_accounts:
                seen_accounts.add(aid)
                rank_val = p.get("rank_tier") or (int(avg_rank) if not np.isnan(avg_rank) else 0)
                candidates.append((aid, int(rank_val)))

        if idx % 20 == 0 or idx == len(match_ids):
            print(f"Fetched {idx}/{len(match_ids)} match details (collected {len(rows)} valid)", flush=True)

    details_df = pd.DataFrame(rows)
    out_path = os.path.join(DATA_DIR, "ranked_match_details.csv")
    details_df.to_csv(out_path, index=False)
    print(f"Saved {len(details_df)} rows to {out_path}", flush=True)
    return details_df, candidates


def compute_player_sequences(
    candidates: list[tuple[int, int]],
    target_players: int = 25,
    min_matches: int = 100,
    max_checks: int = 140,
) -> pd.DataFrame:
    """Fetch chronological ranked match histories for players with public match data."""
    all_rows: list[dict[str, Any]] = []
    players_found = 0

    for idx, (aid, approx_rank) in enumerate(candidates[:max_checks], start=1):
        if players_found >= target_players:
            break

        hist = api_get(
            f"/players/{aid}/matches",
            params={"lobby_type": 7, "game_mode": 22, "limit": 300},
            sleep_s=1.15,
        )
        if not isinstance(hist, list) or len(hist) < min_matches:
            continue

        # Filter out invalid/ultra-short remakes (<10 min) and sort chronologically
        valid = [m for m in hist if (m.get("duration") or 0) > 600 and m.get("radiant_win") is not None]
        if len(valid) < min_matches:
            continue

        valid.sort(key=lambda x: x["start_time"])
        players_found += 1

        prev_win: int | None = None
        streak = 0  # +k for k consecutive wins entering match, -k for k consecutive losses
        for m in valid:
            is_radiant = int((m.get("player_slot") or 0) < 128)
            rad_win = bool(m["radiant_win"])
            win = int((is_radiant == 1 and rad_win) or (is_radiant == 0 and not rad_win))

            all_rows.append({
                "account_id": aid,
                "approx_rank_tier": approx_rank,
                "match_id": m.get("match_id"),
                "start_time": m.get("start_time"),
                "duration": m.get("duration"),
                "player_slot": m.get("player_slot"),
                "is_radiant": is_radiant,
                "radiant_win": int(rad_win),
                "win": win,
                "prev_win": prev_win,
                "entering_streak": streak,
                "hero_id": m.get("hero_id"),
                "kills": m.get("kills"),
                "deaths": m.get("deaths"),
                "assists": m.get("assists"),
                "leaver_status": m.get("leaver_status"),
                "party_size": m.get("party_size"),
            })

            prev_win = win
            if win == 1:
                streak = streak + 1 if streak > 0 else 1
            else:
                streak = streak - 1 if streak < 0 else -1

        print(
            f"[{players_found}/{target_players}] Player {aid} (rank~{approx_rank}): {len(valid)} ranked matches",
            flush=True,
        )

    seq_df = pd.DataFrame(all_rows)
    out_path = os.path.join(DATA_DIR, "player_match_sequences.csv")
    seq_df.to_csv(out_path, index=False)
    print(f"Saved {len(seq_df)} player-match rows ({players_found} players) to {out_path}", flush=True)
    return seq_df


def main() -> None:
    os.makedirs(DATA_DIR, exist_ok=True)
    pub_df = fetch_public_matches(limit=5000)
    sample_ids = stratify_match_ids(pub_df, per_bracket=30)
    _, candidates = fetch_match_details(sample_ids)
    compute_player_sequences(candidates, target_players=25, min_matches=100, max_checks=140)
    print("Data collection complete!", flush=True)


if __name__ == "__main__":
    main()
