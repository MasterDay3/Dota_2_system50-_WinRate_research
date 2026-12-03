"""Player-level features from the cached full match histories, for every collected row.

Run (no API requests, reads data/raw_cache/ only; takes seconds):
    SHARD=3/3 python3 history_features.py
Writes data/history_features/shard{k}of{n}.csv with one row per (match_id, account_id) of data/shards/*.csv
whose player has a cached history on this machine (your own shard and any tail you collected).

Columns:
    baseline_wr   the player's win rate over their whole ranked history, without this match and without the
                  10 games before and after it (so neither the streak nor short-term form is counted)
    n_baseline    number of games behind baseline_wr
    win_streak    wins in a row right before the match (mirror of loss_streak)
    games_24h     ranked games the player started in the 24 hours before this match
    pause_h       hours between the end of the previous ranked game and the start of this one
    loss_streak_check  loss_streak recomputed from the cache (must equal the dataset column)
"""

import csv
import glob
import json
import os

import collect_matches as cm

HERE = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(HERE, "data", "history_features")
WINDOW = 10                    # games on each side of the match left out of baseline_wr
COLUMNS = ["match_id", "account_id", "baseline_wr", "n_baseline", "win_streak", "games_24h", "pause_h",
           "loss_streak_check"]


def load_history(account_id):
    path = os.path.join(cm.CACHE_DIR, "players", str(account_id), "matches.json")
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        games = json.load(f) or []
    return sorted((g for g in games if g.get("radiant_win") is not None), key=lambda g: g["start_time"])


def features(games, match_id):
    """Feature dict for one match of a player's sorted history, or None if the match is not in it."""
    idx = next((i for i, g in enumerate(games) if g["match_id"] == match_id), None)
    if idx is None:
        return None
    wins = [cm.player_won(g["player_slot"], g["radiant_win"]) for g in games]
    rest = wins[:max(0, idx - WINDOW)] + wins[idx + WINDOW + 1:]
    win_streak = loss_streak = 0
    for w in reversed(wins[:idx]):
        if w and not loss_streak:
            win_streak += 1
        elif not w and not win_streak:
            loss_streak += 1
        else:
            break
    start = games[idx]["start_time"]
    prev = games[idx - 1] if idx else None
    return {
        "baseline_wr": round(sum(rest) / len(rest), 4) if rest else None,
        "n_baseline": len(rest),
        "win_streak": win_streak,
        "games_24h": sum(1 for g in games[:idx] if start - g["start_time"] <= 86400),
        "pause_h": round((start - prev["start_time"] - (prev.get("duration") or 0)) / 3600, 3) if prev else None,
        "loss_streak_check": loss_streak,
    }


def main():
    k, n = cm.parse_shard(os.environ.get("SHARD", ""))
    rows = []
    for f in sorted(glob.glob(os.path.join(cm.SHARD_DIR, "*.csv"))):
        rows += cm.read_csv(f)
    rows = cm.dedupe_rows(rows)
    out, mismatched, cache = [], 0, {}
    for r in rows:
        aid = r["account_id"]
        if aid not in cache:
            cache[aid] = load_history(aid)
        if cache[aid] is None:
            continue
        feat = features(cache[aid], r["match_id"])
        if feat is None:
            continue
        mismatched += feat["loss_streak_check"] != r["loss_streak"]
        out.append({"match_id": r["match_id"], "account_id": aid, **feat})
    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, f"shard{k}of{n}.csv")
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS)
        w.writeheader()
        w.writerows(out)
    players = len({r["account_id"] for r in out})
    print(f"wrote {len(out)} rows for {players} players to {os.path.relpath(path, HERE)}; "
          f"loss_streak mismatches: {mismatched} (must be 0)")


if __name__ == "__main__":
    main()
