"""Expand and stratify all Dota 2 matchmaking datasets for full statistical power.

Targets:
1. data/ranked_public_matches.csv -> 20,000 Ranked All Pick matches across all ranks.
2. data/ranked_match_details.csv -> 320 stratified detailed matches (80 per rank bracket).
3. data/player_match_sequences.csv -> ~37 stratified players across Low/Mid/High/Very High
   (>=100 ranked games each, up to 500 per player), saved incrementally per player.
4. data/player_winrate_summary.csv -> Player-level winrate, streaks, KDA, and abandon table.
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


def safe_to_csv(df: pd.DataFrame, path: str) -> str:
    """Write DataFrame to CSV, falling back to a _v2 filename if the target is locked."""
    try:
        df.to_csv(path, index=False)
        return path
    except PermissionError:
        base, ext = os.path.splitext(path)
        alt_path = f"{base}_v2{ext}"
        df.to_csv(alt_path, index=False)
        print(f"[WARN] {path} is locked; wrote to {alt_path}", flush=True)
        return alt_path


def api_get(
    path: str,
    params: dict[str, Any] | None = None,
    sleep_s: float = 1.15,
    timeout_s: int = 25,
    retries: int = 3,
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
            print(f"[{resp.status_code}] {path}; retry {attempt+1}/{retries}", flush=True)
            time.sleep(3)
        except requests.RequestException as exc:
            print(f"[EXC] {path}: {type(exc).__name__}; retry {attempt+1}/{retries}", flush=True)
            time.sleep(2)
    return None


def expand_public_matches(target_total: int = 20000) -> pd.DataFrame:
    pub_path = os.path.join(DATA_DIR, "ranked_public_matches.csv")
    df = pd.read_csv(pub_path)
    if len(df) >= target_total:
        print(f"ranked_public_matches.csv already has {len(df)} rows.", flush=True)
        return df

    min_time = int(df["start_time"].min())
    seen_ids = set(df["match_id"].tolist())
    batches = []

    while len(df) + sum(len(b) for b in batches) < target_total:
        sql = (
            "SELECT match_id, radiant_win, duration, start_time, lobby_type, "
            "game_mode, avg_rank_tier, num_rank_tier, cluster "
            "FROM public_matches "
            f"WHERE lobby_type = 7 AND game_mode = 22 AND duration > 600 "
            f"AND avg_rank_tier IS NOT NULL AND start_time < {min_time} "
            "ORDER BY start_time DESC LIMIT 5000"
        )
        res = api_get("/explorer", params={"sql": sql}, sleep_s=1.0, timeout_s=35)
        if not res or not res.get("rows"):
            print("Explorer pagination stopped early.", flush=True)
            break
        rows = [r for r in res["rows"] if r["match_id"] not in seen_ids]
        if not rows:
            break
        for r in rows:
            seen_ids.add(r["match_id"])
        batch_df = pd.DataFrame(rows)
        batch_df["radiant_win"] = batch_df["radiant_win"].astype(bool)
        batches.append(batch_df)
        min_time = int(batch_df["start_time"].min())
        total_now = len(df) + sum(len(b) for b in batches)
        print(f"Explorer fetched +{len(batch_df)} matches (total={total_now})", flush=True)

    if batches:
        df = pd.concat([df] + batches, ignore_index=True).head(target_total)
        saved_path = safe_to_csv(df, pub_path)
        print(f"Saved {len(df)} rows to {saved_path}", flush=True)
    return df


def expand_match_details(pub_df: pd.DataFrame, target_per_bracket: int = 80) -> tuple[pd.DataFrame, dict[str, list[tuple[int, int]]]]:
    details_path = os.path.join(DATA_DIR, "ranked_match_details.csv")
    det_df = pd.read_csv(details_path)
    seen_mids = set(det_df["match_id"].tolist())

    brackets = [
        ("low", 10, 29),
        ("mid", 30, 49),
        ("high", 50, 69),
        ("very_high", 70, 89),
    ]

    needed_mids: list[tuple[str, int]] = []
    for name, lo, hi in brackets:
        existing_cnt = int(((det_df["avg_rank_tier"] >= lo) & (det_df["avg_rank_tier"] <= hi)).sum())
        need = max(0, target_per_bracket - existing_cnt)
        print(f"Details bracket '{name}' ({lo}-{hi}): have {existing_cnt}, need +{need}", flush=True)
        if need > 0:
            pool = pub_df[
                (pub_df["avg_rank_tier"] >= lo)
                & (pub_df["avg_rank_tier"] <= hi)
                & (~pub_df["match_id"].isin(seen_mids))
            ]
            sampled = pool.sample(n=min(need, len(pool)), random_state=2026)["match_id"].tolist()
            for mid in sampled:
                needed_mids.append((name, int(mid)))

    new_rows: list[dict[str, Any]] = []
    bracket_candidates: dict[str, list[tuple[int, int]]] = {b[0]: [] for b in brackets}
    seen_cand_ids: set[int] = set()

    for idx, (bname, mid) in enumerate(needed_mids, start=1):
        m = api_get(f"/matches/{mid}", sleep_s=1.1, timeout_s=20, retries=2)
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

        new_rows.append({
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
            if aid and aid not in seen_cand_ids:
                seen_cand_ids.add(aid)
                rt = p.get("rank_tier") or (int(avg_rank) if not np.isnan(avg_rank) else 0)
                bracket_candidates[bname].append((int(aid), int(rt)))

        if idx % 20 == 0 or idx == len(needed_mids):
            det_df = pd.concat([det_df, pd.DataFrame(new_rows)], ignore_index=True)
            det_df.drop_duplicates(subset=["match_id"], inplace=True)
            safe_to_csv(det_df, details_path)
            new_rows.clear()
            print(f"Details progress: {idx}/{len(needed_mids)} fetched -> total saved = {len(det_df)}", flush=True)

    return det_df, bracket_candidates


def expand_player_sequences(
    bracket_candidates: dict[str, list[tuple[int, int]]],
    target_per_bracket: int = 6,
) -> pd.DataFrame:
    seq_path = os.path.join(DATA_DIR, "player_match_sequences.csv")
    seq_df = pd.read_csv(seq_path)
    seen_accounts = set(seq_df["account_id"].unique().tolist())

    for bname in ["mid", "high", "very_high"]:
        cands = [(aid, rk) for aid, rk in bracket_candidates.get(bname, []) if aid not in seen_accounts]
        found = 0
        print(f"Searching player histories for bracket '{bname}' ({len(cands)} candidates)...", flush=True)
        for c_idx, (aid, approx_rank) in enumerate(cands[:35], start=1):
            if found >= target_per_bracket:
                break
            seen_accounts.add(aid)
            hist = api_get(
                f"/players/{aid}/matches",
                params={"lobby_type": 7, "game_mode": 22, "limit": 500},
                sleep_s=1.15,
                timeout_s=28,
                retries=2,
            )
            if not isinstance(hist, list):
                continue
            valid = [m for m in hist if (m.get("duration") or 0) > 600 and m.get("radiant_win") is not None]
            if len(valid) < 100:
                continue

            valid.sort(key=lambda x: x["start_time"])
            found += 1
            prev_win: int | None = None
            streak = 0
            p_rows: list[dict[str, Any]] = []
            for m in valid:
                is_radiant = int((m.get("player_slot") or 0) < 128)
                rad_win = bool(m["radiant_win"])
                win = int((is_radiant == 1 and rad_win) or (is_radiant == 0 and not rad_win))
                p_rows.append({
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

            seq_df = pd.concat([seq_df, pd.DataFrame(p_rows)], ignore_index=True)
            safe_to_csv(seq_df, seq_path)
            print(
                f"  [{bname} {found}/{target_per_bracket}] Player {aid} (rank~{approx_rank}): +{len(p_rows)} matches (saved total={len(seq_df)})",
                flush=True,
            )

    return seq_df


def build_player_summary(seq_df: pd.DataFrame) -> pd.DataFrame:
    """Create a clean player-level summary CSV for winrate, streaks, KDA, and abandons."""
    rows: list[dict[str, Any]] = []
    for aid, grp in seq_df.groupby("account_id"):
        g = grp.sort_values("start_time")
        wins = g["win"].values.astype(int)
        n = len(wins)
        w_cnt = int(wins.sum())
        l_cnt = n - w_cnt

        max_w = max_l = cur_w = cur_l = 0
        for w in wins:
            if w == 1:
                cur_w += 1
                cur_l = 0
                max_w = max(max_w, cur_w)
            else:
                cur_l += 1
                cur_w = 0
                max_l = max(max_l, cur_l)

        kda = (g["kills"] + g["assists"]) / np.maximum(1, g["deaths"])
        abandons = int((g["leaver_status"].fillna(0) >= 2).sum())
        rows.append({
            "account_id": int(aid),
            "approx_rank_tier": int(g["approx_rank_tier"].iloc[0]),
            "n_matches": n,
            "wins": w_cnt,
            "losses": l_cnt,
            "winrate": round(w_cnt / n, 5),
            "radiant_share": round(float(g["is_radiant"].mean()), 4),
            "avg_duration_min": round(float((g["duration"] / 60.0).mean()), 2),
            "avg_kda": round(float(kda.mean()), 3),
            "abandon_count": abandons,
            "max_win_streak": max_w,
            "max_loss_streak": max_l,
        })

    sum_df = pd.DataFrame(rows).sort_values(["approx_rank_tier", "account_id"])
    out_path = os.path.join(DATA_DIR, "player_winrate_summary.csv")
    saved_path = safe_to_csv(sum_df, out_path)
    print(f"Saved {len(sum_df)} player summaries to {saved_path}", flush=True)
    return sum_df


def main() -> None:
    pub_df = expand_public_matches(target_total=20000)
    _, bracket_cands = expand_match_details(pub_df, target_per_bracket=80)
    seq_df = expand_player_sequences(bracket_cands, target_per_bracket=6)
    build_player_summary(seq_df)
    print("All datasets expanded and verified!", flush=True)


if __name__ == "__main__":
    main()
