"""Collect a (player, match) dataset from the OpenDota API.

Research question: is a ranked match outcome explained only by the rating difference
between the teams, or does the player's losing streak before the match also matter?

Ratings are reconstructed AT MATCH TIME from /players/{id}/ratings (rank-tier history),
because rank_tier in /matches/{id} is the player's CURRENT rank (see README).

Usage (the work is split between team members by SHARD, see README):
    MODE=discover N_PLAYERS=120 python3 collect_matches.py  # once: writes data/focal_players.csv
    MODE=discover BATCH=2 N_PLAYERS=192 python3 collect_matches.py  # extension: focal_players_b2.csv
    SHARD=2/3 python3 collect_matches.py                    # collect your third of every batch
    BATCH=2 SHARD=2/3 TAIL=24 python3 collect_matches.py    # help: last 24 players of a shard, last first
    MODE=merge python3 collect_matches.py                   # join shards -> data/dota_matches.csv
Optional: OPENDOTA_API_KEY=... (higher rate limit), MATCHES_PER_PLAYER (default 20).
Every response is cached in data/raw_cache/, so an interrupted run continues without
repeating requests: just run the same command again (e.g. the next day).
"""

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request

API = "https://api.opendota.com/api"
HERE = os.path.dirname(os.path.abspath(__file__))
CACHE_DIR = os.path.join(HERE, "data", "raw_cache")
OUTPUT = os.path.join(HERE, "data", "dota_matches.csv")
SHARD_DIR = os.path.join(HERE, "data", "shards")

API_KEY = os.environ.get("OPENDOTA_API_KEY", "").strip()

# python.org builds on macOS ship without a CA bundle; use the system one if none is set
if not os.environ.get("SSL_CERT_FILE") and os.path.exists("/etc/ssl/cert.pem"):
    os.environ["SSL_CERT_FILE"] = "/etc/ssl/cert.pem"

MODE = os.environ.get("MODE", "collect")             # discover | collect | merge
SHARD = os.environ.get("SHARD", "1/1")               # "k/n": take every n-th player, from k
N_PLAYERS = int(os.environ.get("N_PLAYERS", "120"))  # discover only
BATCH = int(os.environ.get("BATCH", "1"))            # discover: batch to write; TAIL: batch to help with
TAIL = int(os.environ.get("TAIL", "0"))              # help a teammate: collect the last TAIL players of SHARD
MATCHES_PER_PLAYER = int(os.environ.get("MATCHES_PER_PLAYER", "20"))
MIN_RATED = 3                 # need >= 3 of 4 teammates and >= 3 of 5 opponents rated
MIN_PLAYER_MATCHES = 5        # focal player needs this many eligible matches
# 2026-08-01 00:00 UTC. Older matches often have anonymous players (account_id = null),
# and rank history (/ratings) only exists since ~Dec 2025.
PERIOD_START = 1785542400
DAILY_RESERVE = 10            # stop when the daily quota drops to this
MAX_CANDIDATES_PER_MATCH = 2  # spread focal players over many discovery matches
MAX_DISCOVERY_PAGES = 30      # /publicMatches pages (100 matches each) per medal
MEDALS = range(1, 9)          # 1 Herald ... 7 Divine, 8 Immortal

COLUMNS = ["match_id", "account_id", "start_time", "duration", "win", "own_rating",
           "team_rating", "opp_rating", "rating_diff", "n_team_rated", "n_opp_rated",
           "loss_streak", "party_size", "n_rated_hist", "abandon_team", "abandon_opp"]
DROPPED_COLUMNS = ["match_id", "account_id", "start_time", "win", "loss_streak", "reason"]
DROPPED_DIR = os.path.join(HERE, "data", "dropped")
ABANDON_STATUS = 2            # leaver_status >= 2: left for too long, abandoned, AFK or never connected


class QuotaExhausted(Exception):
    pass


class ApiUnavailable(Exception):
    """Retries exhausted (persistent 429/5xx/network errors): stop cleanly, rerun later."""


MAX_ATTEMPTS = 8              # 2+4+...+120 s: about 6 minutes of retries per request


# ---------------------------------------------------------------- pure helpers

def backoff_delay(attempt, retry_after=None):
    """Seconds to wait before retry `attempt` (0-based); honours a numeric Retry-After."""
    if retry_after is not None:
        try:
            return min(max(float(retry_after), 1.0), 300.0)
        except ValueError:
            pass
    return float(min(2 ** (attempt + 1), 120))


def rank_to_scale(rank_tier):
    """rank_tier (tens = medal, ones = star) -> 1..35 for Herald 1..Divine 5, 36 = Immortal."""
    if rank_tier is None:
        return None
    medal, star = divmod(int(rank_tier), 10)
    if medal == 8:
        return 36
    if 1 <= medal <= 7 and 1 <= star <= 5:
        return (medal - 1) * 5 + star
    return None


def days_from_civil(y, m, d):
    """Days since 1970-01-01 for a Gregorian date (H. Hinnant's algorithm)."""
    y -= m <= 2
    era = (y if y >= 0 else y - 399) // 400
    yoe = y - era * 400
    doy = (153 * (m + (-3 if m > 2 else 9)) + 2) // 5 + d - 1
    doe = yoe * 365 + yoe // 4 - yoe // 100 + doy
    return era * 146097 + doe - 719468


def iso_to_unix(s):
    """'2025-12-20T19:00:37.446Z' -> Unix seconds (UTC)."""
    date, clock = s.rstrip("Z").split("T")
    y, mo, d = (int(x) for x in date.split("-"))
    hh, mm, ss = clock.split(":")
    return days_from_civil(y, mo, d) * 86400 + int(hh) * 3600 + int(mm) * 60 + int(float(ss))


def rank_at(history, t, current_rank_tier=None):
    """Scaled rank of a player at time t.

    history: list of {"time": iso, "rank_tier": int} from /players/{id}/ratings.
    - history not empty: rank from the last entry recorded strictly before t, or None if
      t is before the first entry. The match result cannot leak in.
    - history empty: OpenDota writes an entry whenever it sees a changed rank, so an empty
      history means no change was seen since history began (~Dec 2025, before PERIOD_START);
      the current rank_tier is then the rank at t.
    """
    if not history:
        return rank_to_scale(current_rank_tier)
    best_t, best = None, None
    for e in history or []:
        et = iso_to_unix(e["time"])
        if et < t and (best_t is None or et > best_t):
            best_t, best = et, e.get("rank_tier")
    return rank_to_scale(best)


def player_won(player_slot, radiant_win):
    return int((player_slot < 128) == bool(radiant_win))


def abandons(players):
    """Number of players who abandoned (leaver_status >= 2); 0 and 1 (short disconnect) do not count."""
    return sum((p.get("leaver_status") or 0) >= ABANDON_STATUS for p in players)


def loss_streaks(history):
    """{match_id: consecutive losses immediately before that match} over the full history.

    history: /players/{id}/matches rows; games without a result are ignored.
    """
    games = sorted((g for g in history if g.get("radiant_win") is not None),
                   key=lambda g: g["start_time"])
    out, streak = {}, 0
    for g in games:
        out[g["match_id"]] = streak
        streak = 0 if player_won(g["player_slot"], g["radiant_win"]) else streak + 1
    return out


def pseudo_random_key(match_id, account_id):
    """Deterministic shuffle key, so the sample is reproducible across runs."""
    return (match_id * 2654435761 + account_id * 40503) % 4294967291


def first_rating_time(ratings):
    """Unix time of the earliest rank-history entry, or None if there is no history."""
    times = [iso_to_unix(e["time"]) for e in ratings or []]
    return min(times) if times else None


def sample_matches(history, account_id, k, since=PERIOD_START):
    """Up to k eligible matches (ranked, has result, after `since`) in pseudo-random order.

    `since` is the later of PERIOD_START and the player's first rank-history entry,
    so own_rating at match time is known for every sampled match.
    """
    eligible = [g for g in history
                if g.get("lobby_type") == 7 and g.get("radiant_win") is not None
                and g["start_time"] > since]
    eligible.sort(key=lambda g: pseudo_random_key(g["match_id"], account_id))
    return eligible[:k]


def mean(xs):
    return sum(xs) / len(xs) if xs else None


def quantile(sorted_xs, q):
    """Linear-interpolation quantile of an already sorted list."""
    if not sorted_xs:
        return None
    pos = (len(sorted_xs) - 1) * q
    lo = int(pos)
    hi = min(lo + 1, len(sorted_xs) - 1)
    return sorted_xs[lo] + (sorted_xs[hi] - sorted_xs[lo]) * (pos - lo)


def pearson(xs, ys):
    n = len(xs)
    if n < 3:
        return None
    mx, my = sum(xs) / n, sum(ys) / n
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    sxx = sum((x - mx) ** 2 for x in xs)
    syy = sum((y - my) ** 2 for y in ys)
    return sxy / (sxx * syy) ** 0.5 if sxx and syy else None


# ---------------------------------------------------------------- API client

class Client:
    def __init__(self):
        self.min_interval = 0.21 if API_KEY else 1.05   # 300/min with key, 60/min without
        self.last = 0.0
        self.requests = 0
        self.remaining_day = None

    def _path(self, key):
        return os.path.join(CACHE_DIR, key + ".json")

    def get(self, endpoint, params=None, cache_key=None, trim=None):
        """Cached GET. Returns parsed JSON (None for 404). Raises QuotaExhausted."""
        path = self._path(cache_key)
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                return json.load(f)
        query = dict(params or {})
        if API_KEY:
            query["api_key"] = API_KEY
        url = API + endpoint + ("?" + urllib.parse.urlencode(query, doseq=True) if query else "")
        data = self._fetch(url, endpoint)
        if trim and data is not None:
            data = trim(data)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f)
        os.replace(tmp, path)
        return data

    def _fetch(self, url, label):
        for attempt in range(MAX_ATTEMPTS):
            if self.remaining_day is not None and self.remaining_day <= DAILY_RESERVE and not API_KEY:
                raise QuotaExhausted
            wait = self.min_interval - (time.time() - self.last)
            if wait > 0:
                time.sleep(wait)
            self.last = time.time()
            self.requests += 1
            req = urllib.request.Request(url, headers={"User-Agent": "stats-coursework-collector"})
            try:
                with urllib.request.urlopen(req, timeout=30) as resp:
                    self._read_limits(resp.headers)
                    return json.loads(resp.read().decode("utf-8"))
            except urllib.error.HTTPError as e:
                self._read_limits(e.headers)
                if e.code == 404:
                    return None
                if e.code == 429 and self.remaining_day == 0:
                    raise QuotaExhausted
                if e.code != 429 and e.code < 500:
                    raise
                delay = backoff_delay(attempt, e.headers.get("Retry-After") if e.headers else None)
                print(f"  HTTP {e.code} on {label}, retry {attempt + 1} in {delay:.0f} s")
            except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
                delay = backoff_delay(attempt)
                print(f"  network error on {label}: {e}, retry {attempt + 1} in {delay:.0f} s")
            time.sleep(delay)
        raise ApiUnavailable(label)

    def _read_limits(self, headers):
        v = headers.get("x-rate-limit-remaining-day") if headers else None
        if v is not None:
            try:
                self.remaining_day = int(v)
            except ValueError:
                pass


MATCH_PLAYER_FIELDS = ("account_id", "player_slot", "party_id", "party_size", "rank_tier",
                       "leaver_status")


def trim_match(m):
    """Keep only what the dataset uses (raw matches can be ~100 KB each)."""
    keep = {k: m.get(k) for k in ("match_id", "start_time", "duration", "lobby_type",
                                  "game_mode", "radiant_win")}
    keep["players"] = [{k: p.get(k) for k in MATCH_PLAYER_FIELDS} for p in m.get("players", [])]
    return keep


HISTORY_FIELDS = ["start_time", "radiant_win", "player_slot", "lobby_type", "game_mode",
                  "duration", "average_rank", "party_size"]


def get_match(c, match_id):
    return c.get(f"/matches/{match_id}", cache_key=f"matches/{match_id}", trim=trim_match)


def get_history(c, account_id):
    return c.get(f"/players/{account_id}/matches",
                 params={"lobby_type": 7, "project": HISTORY_FIELDS},
                 cache_key=f"players/{account_id}/matches") or []


def get_ratings(c, account_id):
    return c.get(f"/players/{account_id}/ratings",
                 cache_key=f"players/{account_id}/ratings") or []



# ---------------------------------------------------------------- step 1: players

def interleave(groups):
    """Round-robin over the groups: [[a1, a2], [b1]] -> [a1, b1, a2]."""
    out = []
    for i in range(max((len(g) for g in groups), default=0)):
        out.extend(g[i] for g in groups if i < len(g))
    return out


def discover_players(c, exclude=frozenset()):
    """~N_PLAYERS public focal players spread over the 8 medals (by current rank).

    Players in `exclude` (earlier batches) are skipped. Returns [(account_id, current_rank_tier)]
    interleaved by medal, so a shard that is only partly collected still covers every medal.
    """
    per_medal = -(-N_PLAYERS // len(MEDALS))
    chosen, seen = [], set(exclude)
    for medal in MEDALS:
        found, before = [], None
        for page in range(MAX_DISCOVERY_PAGES):
            if len(found) >= per_medal:
                break
            params = {"min_rank": medal * 10, "max_rank": medal * 10 + 5}
            if before:
                params["less_than_match_id"] = before
            pm = c.get("/publicMatches", params=params,
                       cache_key=f"publicMatches/medal{medal}_p{page}") or []
            if not pm:
                break
            before = min(row["match_id"] for row in pm)
            for row in pm:
                if len(found) >= per_medal:
                    break
                if row.get("lobby_type") != 7:
                    continue
                m = get_match(c, row["match_id"])
                if not m:
                    continue
                taken = 0
                for p in m["players"]:
                    if taken >= MAX_CANDIDATES_PER_MATCH or len(found) >= per_medal:
                        break
                    aid, rt = p.get("account_id"), p.get("rank_tier")
                    if not aid or rt is None or rt // 10 != medal or aid in seen:
                        continue
                    seen.add(aid)
                    hist = get_history(c, aid)
                    if len(sample_matches(hist, aid, MIN_PLAYER_MATCHES)) < MIN_PLAYER_MATCHES:
                        continue        # private profile or too few ranked games in the period
                    found.append((aid, rt))
                    taken += 1
        print(f"medal {medal}: {len(found)} players")
        chosen.append(found)
    return interleave(chosen)


def batch_paths(b, data_dir=os.path.join(HERE, "data")):
    """(focal players file, shard file prefix) of batch b; batch 1 keeps the original names."""
    if b == 1:
        return os.path.join(data_dir, "focal_players.csv"), "shard"
    return os.path.join(data_dir, f"focal_players_b{b}.csv"), f"b{b}_shard"


def existing_batches(data_dir=os.path.join(HERE, "data")):
    b = 1
    while os.path.exists(batch_paths(b, data_dir)[0]):
        b += 1
    return list(range(1, b))


def claimed_tail(files, prefix, k, n):
    """Players at the end of shard k/n already taken by a helper file {prefix}{k}of{n}_tail{N}.csv."""
    start = f"{prefix}{k}of{n}_tail"
    sizes = [f[len(start):-4] for f in files if f.startswith(start) and f.endswith(".csv")]
    return max((int(x) for x in sizes if x.isdigit()), default=0)


def dedupe_rows(rows):
    """Keeps the first row of every (account_id, match_id): a helper and the shard owner may overlap."""
    seen, out = set(), []
    for r in rows:
        key = (r["account_id"], r["match_id"])
        if key not in seen:
            seen.add(key)
            out.append(r)
    return out


def write_players(players, path):
    with open(path, "w", encoding="utf-8") as f:
        f.write("account_id,rank_tier_at_discovery\n")
        for aid, rt in players:
            f.write(f"{aid},{rt}\n")


def read_players(path):
    with open(path, encoding="utf-8") as f:
        lines = f.read().split("\n")[1:]
    return [int(line.split(",")[0]) for line in lines if line.strip()]


def parse_shard(s):
    k, n = (int(x) for x in s.split("/"))
    if not 1 <= k <= n:
        raise ValueError(f"bad SHARD {s!r}: expected k/n with 1 <= k <= n")
    return k, n


def shard_players(players, k, n):
    """Every n-th player starting at k (1-based): each shard gets all medals."""
    return players[k - 1::n]


# ---------------------------------------------------------------- steps 2-3: rows

def rate_side(c, players, t, needed, stats=None):
    """Ratings at time t for one side, stopping early once `needed` can't be reached."""
    ratings, unknown = [], 0
    max_unknown = len(players) - needed
    for p in players:
        r = None
        if p.get("account_id") and p.get("rank_tier") is not None:
            # no current rank in OpenDota means no rank history either: skip the request
            history = get_ratings(c, p["account_id"])
            r = rank_at(history, t, p["rank_tier"])
            if stats is not None and r is not None:
                stats["rated_from_history" if history else "rated_from_unchanged"] += 1
        if r is None:
            unknown += 1
            if unknown > max_unknown:
                return ratings, unknown, False
        else:
            ratings.append(r)
    return ratings, unknown, True


def build_row(c, account_id, match_id, streaks, own_history, stats, dropped=None):
    """One dataset row, or None; a dropped (player, match) is appended to `dropped` with its reason."""
    m = get_match(c, match_id)

    def drop(reason, counter, win=None):
        stats[counter] += 1
        if dropped is not None:
            dropped.append({"match_id": match_id, "account_id": account_id,
                            "start_time": (m or {}).get("start_time"), "win": win,
                            "loss_streak": streaks.get(match_id), "reason": reason})

    if not m or m.get("lobby_type") != 7 or m.get("radiant_win") is None:
        return drop("not_ranked", "skipped_not_ranked")
    me = next((p for p in m["players"] if p.get("account_id") == account_id), None)
    if me is None:
        return drop("focal_missing", "skipped_focal_missing")
    radiant = me["player_slot"] < 128
    win = player_won(me["player_slot"], m["radiant_win"])
    mates = [p for p in m["players"] if (p["player_slot"] < 128) == radiant and p is not me]
    opps = [p for p in m["players"] if (p["player_slot"] < 128) != radiant]
    t = m["start_time"]
    source = {"rated_from_history": 0, "rated_from_unchanged": 0}   # where this row's ranks come from

    team, team_unknown, ok = rate_side(c, mates, t, MIN_RATED, source)
    stats["checked_players"] += len(team) + team_unknown
    stats["missing_players"] += team_unknown
    if not ok or len(mates) != 4:
        return drop("team_unrated", "dropped_team", win)
    opp, opp_unknown, ok = rate_side(c, opps, t, MIN_RATED, source)
    stats["checked_players"] += len(opp) + opp_unknown
    stats["missing_players"] += opp_unknown
    if not ok or len(opps) != 5:
        return drop("opp_unrated", "dropped_opp", win)
    for k, v in source.items():
        stats[k] += v

    own = rank_at(own_history, t, me.get("rank_tier"))
    team_rating, opp_rating = mean(team), mean(opp)
    row = {
        "match_id": match_id, "account_id": account_id, "start_time": t,
        "duration": m.get("duration"), "win": win,
        "own_rating": own, "team_rating": round(team_rating, 3), "opp_rating": round(opp_rating, 3),
        "rating_diff": round(team_rating - opp_rating, 3),
        "n_team_rated": len(team), "n_opp_rated": len(opp),
        "loss_streak": streaks.get(match_id), "party_size": me.get("party_size"),
        "n_rated_hist": source["rated_from_history"],
        "abandon_team": abandons(mates + [me]), "abandon_opp": abandons(opps),
    }
    # validation only (not in the CSV): lobby mean of reconstructed ranks vs OpenDota's
    # own match-time average_rank of the same match
    avg = stats["avg_rank_by_match"].get(f"{account_id}:{match_id}")
    lobby = mean(team + opp + ([own] if own is not None else []))
    if avg is not None:
        stats["validation"].append([round(lobby, 3), avg])
    return row


def collect(c, players, stats, rows, dropped=None):
    """Appends to `rows` (and `dropped`) in place, so they survive a QuotaExhausted mid-run."""
    for i, aid in enumerate(players, 1):
        hist = get_history(c, aid)
        streaks = loss_streaks(hist)
        for g in hist:
            stats["avg_rank_by_match"][f"{aid}:{g['match_id']}"] = rank_to_scale(g.get("average_rank"))
        own_history = get_ratings(c, aid)
        since = max(first_rating_time(own_history) or PERIOD_START, PERIOD_START)
        stats["players_done"] += 1
        for g in sample_matches(hist, aid, MATCHES_PER_PLAYER, since):
            stats["sampled"] += 1
            row = build_row(c, aid, g["match_id"], streaks, own_history, stats, dropped)
            if row:
                rows.append(row)
        print(f"player {i}/{len(players)} {aid}: rows so far {len(rows)}, "
              f"requests {c.requests}, day quota left {c.remaining_day}")


# ---------------------------------------------------------------- output + report

COUNTERS = ("players_total", "players_done", "sampled", "dropped_team", "dropped_opp",
            "skipped_not_ranked", "skipped_focal_missing", "checked_players", "missing_players",
            "rated_from_history", "rated_from_unchanged")


def write_csv(rows, path, columns=COLUMNS):
    rows = sorted(rows, key=lambda r: (r["account_id"], r["start_time"] or 0))
    with open(path, "w", encoding="utf-8") as f:
        f.write(",".join(columns) + "\n")
        for r in rows:
            f.write(",".join("" if r.get(k) is None else str(r[k]) for k in columns) + "\n")


def parse_value(v):
    if v == "":
        return None
    try:
        return float(v) if "." in v else int(v)
    except ValueError:
        return v                                  # text, e.g. the drop reason


def read_csv(path):
    with open(path, encoding="utf-8") as f:
        lines = [line for line in f.read().split("\n") if line.strip()]
    header = lines[0].split(",")
    rows = []
    for line in lines[1:]:
        vals = line.split(",")
        rows.append({k: parse_value(v) for k, v in zip(header, vals)})
    return rows


def validation_agreement(pairs):
    """(mean |difference|, share with |difference| <= 1 step) of (reconstructed, OpenDota) lobby ranks."""
    diffs = [abs(a - b) for a, b in pairs]
    return sum(diffs) / len(diffs), sum(d <= 1 for d in diffs) / len(diffs)


def describe(name, xs):
    xs = sorted(x for x in xs if x is not None)
    if not xs:
        print(f"  {name}: no data")
        return
    qs = ", ".join(f"q{int(q * 100)}={quantile(xs, q):.2f}" for q in (0.1, 0.25, 0.5, 0.75, 0.9))
    print(f"  {name}: n={len(xs)} min={xs[0]} max={xs[-1]} mean={sum(xs) / len(xs):.3f} {qs}")


def report(rows, stats, status):
    print("\n================ REPORT ================")
    print(f"status: {status}")
    print(f"focal players: {stats['players_done']} of {stats['players_total']} processed, "
          f"sampled (player, match) pairs: {stats['sampled']}")
    print(f"rows kept: {len(rows)}, players with rows: {len({r['account_id'] for r in rows})}, "
          f"unique matches: {len({r['match_id'] for r in rows})}")
    dropped = stats["dropped_team"] + stats["dropped_opp"]
    print(f"dropped (< {MIN_RATED} rated): {dropped} "
          f"(teammates {stats['dropped_team']}, opponents {stats['dropped_opp']}); "
          f"skipped: not ranked {stats['skipped_not_ranked']}, "
          f"focal anonymous {stats['skipped_focal_missing']}")
    if stats["checked_players"]:
        print(f"missing rating among checked other players: "
              f"{stats['missing_players'] / stats['checked_players']:.1%} "
              f"(early stop: only players actually checked are counted)")
    rated = stats["rated_from_history"] + stats["rated_from_unchanged"]
    if rated:
        print(f"ratings from history: {stats['rated_from_history']}, "
              f"from unchanged current rank: {stats['rated_from_unchanged']} "
              f"({stats['rated_from_unchanged'] / rated:.1%})")
    if not rows:
        return
    own_missing = sum(r["own_rating"] is None for r in rows) / len(rows)
    print(f"own_rating missing in kept rows: {own_missing:.1%}")
    print(f"overall win rate: {sum(r['win'] for r in rows) / len(rows):.3f}")
    describe("loss_streak", [r["loss_streak"] for r in rows])
    describe("rating_diff", [r["rating_diff"] for r in rows])
    describe("own_rating", [r["own_rating"] for r in rows])
    pairs = stats["validation"]
    if pairs:
        r_val = pearson([p[0] for p in pairs], [p[1] for p in pairs])
        gap = mean([p[0] - p[1] for p in pairs])
        mad, within = validation_agreement(pairs)
        print(f"validation, lobby mean of reconstructed ranks vs OpenDota match-time "
              f"average_rank: n={len(pairs)}, r={'n/a' if r_val is None else round(r_val, 3)}, "
              f"mean difference={gap:+.2f} steps, mean |difference|={mad:.2f} steps, "
              f"within 1 step: {within:.1%} (r is driven by the spread between medals)")
    print("cross-check on opendota.com (winner, duration, focal player in the match, party size):")
    for r in sorted(rows, key=lambda r: pseudo_random_key(r["match_id"], 7))[:3]:
        print(f"  https://www.opendota.com/matches/{r['match_id']}  account {r['account_id']} "
              f"win={r['win']} duration={r['duration']}s party_size={r['party_size']} "
              f"loss_streak={r['loss_streak']}")


def new_stats():
    stats = {k: 0 for k in COUNTERS}
    stats["avg_rank_by_match"] = {}
    stats["validation"] = []
    return stats


def run_discover(c):
    path, _ = batch_paths(BATCH)
    if os.path.exists(path):
        raise SystemExit(f"{os.path.relpath(path, HERE)} already exists; pick a new BATCH")
    if BATCH != 1 and existing_batches() != list(range(1, BATCH)):
        raise SystemExit(f"batches must be numbered without gaps: create batch {len(existing_batches()) + 1}")
    exclude = {aid for b in existing_batches() for aid in read_players(batch_paths(b)[0])}
    players = discover_players(c, exclude)
    write_players(players, path)
    print(f"wrote {len(players)} players to {os.path.relpath(path, HERE)}")


def run_collect(c):
    batches = existing_batches()
    if not batches:
        raise SystemExit("data/focal_players.csv not found: git pull, or run MODE=discover first")
    k, n = parse_shard(SHARD)
    if TAIL:
        if BATCH not in batches:
            raise SystemExit(f"batch {BATCH} not found: git pull")
        collect_shard(c, BATCH, k, n, tail=TAIL)
        return
    for b in batches:
        if collect_shard(c, b, k, n) != "complete":
            return
    print(f"\nall batches complete ({len(batches)}): shard {k}/{n} is done")


def collect_shard(c, b, k, n, tail=0):
    """Collects shard k/n of batch b, writes its csv + stats and returns the status.

    tail > 0: a helper collects the last `tail` players of the shard (last first) into a separate
    file; the shard owner's runs then skip those players (see claimed_tail).
    """
    players_file, prefix = batch_paths(b)
    players = shard_players(read_players(players_file), k, n)
    if tail:
        players, name = players[-tail:][::-1], f"{prefix}{k}of{n}_tail{tail}"
    else:
        files = os.listdir(SHARD_DIR) if os.path.isdir(SHARD_DIR) else []
        claimed, name = claimed_tail(files, prefix, k, n), f"{prefix}{k}of{n}"
        if claimed:
            players = players[:-claimed]
            print(f"\n(the last {claimed} players of this shard are collected by a helper: skipped)")
    print(f"\nbatch {b}, shard {k}/{n}{' tail' if tail else ''}: {len(players)} focal players "
          f"x up to {MATCHES_PER_PLAYER} matches")
    stats, rows, dropped, status = new_stats(), [], [], "complete"
    stats["players_total"] = len(players)
    try:
        collect(c, players, stats, rows, dropped)
    except QuotaExhausted:
        status = "PARTIAL: daily quota reached, run the same command again tomorrow"
        print("\nDaily quota reached. Everything fetched so far is cached.")
    except ApiUnavailable as e:
        status = "PARTIAL: API kept failing, run the same command again later"
        print(f"\nOpenDota kept failing on {e}. Everything fetched so far is cached.")
    os.makedirs(SHARD_DIR, exist_ok=True)
    base = os.path.join(SHARD_DIR, name)
    write_csv(rows, base + ".csv")
    os.makedirs(DROPPED_DIR, exist_ok=True)
    write_csv(dropped, os.path.join(DROPPED_DIR, name + ".csv"), DROPPED_COLUMNS)
    del stats["avg_rank_by_match"]
    stats["status"] = status
    with open(base + "_stats.json", "w", encoding="utf-8") as f:
        json.dump(stats, f, indent=1)
    print(f"wrote {len(rows)} rows to {os.path.relpath(base, HERE)}.csv (+ _stats.json); "
          f"requests this run: {c.requests}, day quota left: {c.remaining_day}")
    report(rows, stats, status)
    return status


def run_merge():
    files = sorted(f for f in os.listdir(SHARD_DIR) if f.endswith(".csv"))
    rows, stats, statuses = [], new_stats(), []
    for f in files:
        rows += read_csv(os.path.join(SHARD_DIR, f))
        with open(os.path.join(SHARD_DIR, f[:-4] + "_stats.json"), encoding="utf-8") as fh:
            s = json.load(fh)
        for k in COUNTERS:
            stats[k] += s.get(k, 0)
        stats["validation"] += s.get("validation", [])
        statuses.append(f"{f[:-4]}: {s.get('status')}")
    unique = dedupe_rows(rows)
    write_csv(unique, OUTPUT)
    if os.path.isdir(DROPPED_DIR):
        dropped = []
        for f in sorted(os.listdir(DROPPED_DIR)):
            if f.endswith(".csv"):
                dropped += read_csv(os.path.join(DROPPED_DIR, f))
        dropped = dedupe_rows(dropped)
        write_csv(dropped, OUTPUT[:-4] + "_dropped.csv", DROPPED_COLUMNS)
        print(f"dropped (player, match) pairs with reasons: {len(dropped)} -> "
              f"{os.path.relpath(OUTPUT[:-4] + '_dropped.csv', HERE)}")
    print(f"merged {len(files)} shards, {len(unique)} rows ({len(rows) - len(unique)} duplicates removed) "
          f"-> {os.path.relpath(OUTPUT, HERE)}")
    rows = unique
    report(rows, stats, "; ".join(statuses))


def main():
    print(f"mode {MODE}; API key: {'yes' if API_KEY else 'no'}")
    os.makedirs(CACHE_DIR, exist_ok=True)
    if MODE == "merge":
        run_merge()
        return
    c = Client()
    if MODE == "discover":
        try:
            run_discover(c)
        except QuotaExhausted:
            print("Daily quota reached during discovery; rerun tomorrow (cached).")
        except ApiUnavailable as e:
            print(f"OpenDota kept failing on {e}; rerun later (cached).")
    elif MODE == "collect":
        run_collect(c)
    else:
        raise SystemExit(f"unknown MODE {MODE!r}: use discover, collect or merge")


if __name__ == "__main__":
    main()
