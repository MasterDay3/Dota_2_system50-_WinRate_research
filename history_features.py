"""Player-history data for the report, built from the cached full match histories (no API requests).

Run (takes seconds; every team member can run it, results from several machines are merged):
    python3 history_features.py

Writes two files that the report reads, so it does not need anyone's local cache:

data/history_features.csv: one row per (match_id, account_id) of data/shards/*.csv whose focal player has a cached
history on this machine. Rows already in the file are kept, new ones are added.
    baseline_wr   the player's win rate over their whole ranked history, without this match and without the
                  10 games before and after it (so neither the streak nor short-term form is counted)
    n_baseline    number of games behind baseline_wr
    win_streak    wins in a row right before the match (mirror of loss_streak)
    games_24h     ranked games the player started in the 24 hours before this match
    pause_h       hours between the end of the previous ranked game and the start of this one
    loss_streak_check  loss_streak recomputed from the cache (must equal the dataset column)

data/focal_results.csv: one row per focal player: the results (1 = win, 0 = loss) of all their ranked games with a
result since 2024-01-01, in time order, as one string. Used for the runs and permutation tests. A player already in
the file is replaced only by a longer (more recent) history.
    account_id, first_start, last_start, n_games, results
"""

import csv
import glob
import json
import os

import collect_matches as cm

HERE = os.path.dirname(os.path.abspath(__file__))
FEATURES = os.path.join(HERE, "data", "history_features.csv")
RESULTS = os.path.join(HERE, "data", "focal_results.csv")
WINDOW = 10                    # games on each side of the match left out of baseline_wr
RESULTS_SINCE = 1704067200     # 2024-01-01 00:00 UTC
COLUMNS = ["match_id", "account_id", "baseline_wr", "n_baseline", "win_streak", "games_24h", "pause_h",
           "loss_streak_check"]
RESULT_COLUMNS = ["account_id", "first_start", "last_start", "n_games", "results"]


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


def results_row(account_id, games, since=RESULTS_SINCE):
    """Compact record of a player's results since `since`, or None if there are no games."""
    games = [g for g in games if g["start_time"] >= since]
    if not games:
        return None
    return {"account_id": account_id, "first_start": games[0]["start_time"], "last_start": games[-1]["start_time"],
            "n_games": len(games),
            "results": "".join(str(cm.player_won(g["player_slot"], g["radiant_win"])) for g in games)}


def merge_results(old, new):
    """Per player keep the record with more games (a later download of the same history)."""
    out = {r["account_id"]: r for r in old}
    for r in new:
        if r["account_id"] not in out or r["n_games"] > out[r["account_id"]]["n_games"]:
            out[r["account_id"]] = r
    return [out[k] for k in sorted(out)]


def read_table(path):
    if not os.path.exists(path):
        return []
    with open(path, newline="", encoding="utf-8") as f:
        return [{k: (v if k == "results" else cm.parse_value(v)) for k, v in r.items()} for r in csv.DictReader(f)]


def write_table(rows, path, columns):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=columns)
        w.writeheader()
        w.writerows(rows)


def main():
    rows = []
    for f in sorted(glob.glob(os.path.join(cm.SHARD_DIR, "*.csv"))):
        rows += cm.read_csv(f)
    rows = cm.dedupe_rows(rows)
    focal = []
    for b in cm.existing_batches():
        focal += cm.read_players(cm.batch_paths(b)[0])

    histories = {aid: load_history(aid) for aid in set(focal) | {r["account_id"] for r in rows}}
    histories = {aid: h for aid, h in histories.items() if h}

    old = read_table(FEATURES)
    done = {(r["match_id"], r["account_id"]) for r in old}
    added, mismatched = [], 0
    for r in rows:
        key = (r["match_id"], r["account_id"])
        if key in done or r["account_id"] not in histories:
            continue
        feat = features(histories[r["account_id"]], r["match_id"])
        if feat is None:
            continue
        mismatched += feat["loss_streak_check"] != r["loss_streak"]
        added.append({"match_id": r["match_id"], "account_id": r["account_id"], **feat})
    feats = sorted(old + added, key=lambda r: (r["account_id"], r["match_id"]))
    write_table(feats, FEATURES, COLUMNS)
    print(f"{os.path.relpath(FEATURES, HERE)}: {len(feats)} of {len(rows)} dataset rows "
          f"({len(added)} added on this machine); loss_streak mismatches among added: {mismatched} (must be 0)")

    new = [results_row(aid, histories[aid]) for aid in focal if aid in histories]
    res = merge_results(read_table(RESULTS), [r for r in new if r])
    write_table(res, RESULTS, RESULT_COLUMNS)
    print(f"{os.path.relpath(RESULTS, HERE)}: {len(res)} of {len(focal)} focal players, "
          f"{sum(r['n_games'] for r in res)} games since 2024-01-01")


if __name__ == "__main__":
    main()
