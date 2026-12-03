# Dota 2: matchmaking and losing streaks

University statistics project. Research question: in Dota 2 ranked matches, is the outcome explained only by the
rating difference between the teams, or does a player's losing streak before the match also matter? And does
matchmaking give a player stronger opponents or weaker teammates after a losing streak?

- Hypotheses and statistical methods: [methodology.md](methodology.md)
- Project requirements: [statement.txt](statement.txt)
- Who collects what: [maksym.md](maksym.md), [nastya.md](nastya.md) (Mykola runs shard 1 and the merge)

## Dataset: `data/dota_matches.csv`

**One row = one ranked match from the point of view of one sampled ("focal") player.**

| Column | Meaning |
|---|---|
| `match_id` | OpenDota / Valve match id |
| `account_id` | focal player (32-bit Steam account id) |
| `start_time` | match start, Unix seconds (UTC) |
| `duration` | match length in seconds |
| `win` | 1 if the focal player's team won, else 0 |
| `own_rating` | focal player's rating **at match time** (scale below) |
| `team_rating` | mean rating of the focal player's 4 teammates, **excluding** the player, over those with a known rating |
| `opp_rating` | mean rating of the 5 opponents, over those with a known rating |
| `rating_diff` | `team_rating − opp_rating` |
| `n_team_rated`, `n_opp_rated` | how many teammates (0–4) / opponents (0–5) had a known rating; always ≥ 3 in the file |
| `loss_streak` | number of consecutive losses immediately **before** this match, computed over the player's full ranked history |
| `party_size` | size of the focal player's party (1 = solo queue) |
| `n_rated_hist` | how many of the rated teammates and opponents got their rank from a real rank-history entry (rule 1 below); the rest come from an unchanged current rank (rule 2) |
| `abandon_team`, `abandon_opp` | players who abandoned the match (`leaver_status ≥ 2`) on the focal player's side (including them) / on the opposing side |

Map side (Radiant/Dire) is used only to determine `win` and is not a variable in the dataset.

### Source and endpoints

Data source: [OpenDota API](https://docs.opendota.com) (`https://api.opendota.com/api`), collected from
2026-11-28 onwards.

| Endpoint | Used for |
|---|---|
| `/publicMatches?min_rank=&max_rank=` | recent ranked matches per medal, to find focal players |
| `/players/{account_id}/matches?lobby_type=7` | full ranked history of a focal player → `loss_streak`, match sample |
| `/matches/{match_id}` | the 10 players of a match, sides, party size, winner |
| `/players/{account_id}/ratings` | rank-tier history of a player → rating at match time |

### Rating at match time (important)

`rank_tier` in `/matches/{match_id}` is **the player's current rank, not their rank at the time of the match**.
OpenDota joins it from its table of current ranks whenever the match is viewed
([`buildMatch.ts`](https://github.com/odota/core/blob/master/svc/util/buildMatch.ts)). Ranks move fast (we saw a
player go from Legend 2 to Ancient 2 in 17 days), and winners move up after the match, so current ranks would leak
the outcome into `rating_diff`.

We therefore reconstruct every player's rank at match time from `/players/{id}/ratings`, which lists
`(time, rank_tier)` each time OpenDota observed a **changed** rank (history exists since about December 2025):

1. history not empty → rank from the **last entry recorded strictly before** `start_time`; unknown if the match is
   older than the first entry;
2. history empty → OpenDota never observed a change, so the rank has not changed since the history began and the
   current `rank_tier` is the rank at match time;
3. no account id or no rank at all → unknown.

Only entries before the match are used, so the match result cannot leak into the ratings. OpenDota records a change
when it next checks the profile, so a reconstructed rank can lag the true one by a few days (noise, not bias
towards winners).

**Check:** OpenDota stores its own match-time average rank of each lobby (`average_rank` in the player history).
The collector compares it with the lobby mean of our reconstructed ranks and prints the correlation, the mean
difference, the mean absolute difference and the share of lobbies within one step. The correlation (≈ 0.99) is
high mostly because lobbies of different medals are far apart, so the absolute agreement (mean |difference| ≈ 0.9
step, ~76% within one step) is the more honest number. `average_rank` comes from the same OpenDota rank table, so it
checks consistency, not the staleness of rule 2.

**Rule 2 is the weak point.** Only ~43% of the ranks of other players come from a real history entry; the rest are
current ranks of players whose history is empty. An empty history most likely means that OpenDota has not refreshed
the profile since the history began, not that the rank stayed the same, so such a rank can be months old. It is
still a value from before the match (no leak of the result), but it is noisy. `n_rated_hist` lets the analysis
check how results change when most ranks of a row come from real history.

### Rating scale

`rank_tier` is a two-digit code: tens = medal (1 Herald, 2 Guardian, 3 Crusader, 4 Archon, 5 Legend, 6 Ancient,
7 Divine, 8 Immortal), ones = star (1–5). Example: 34 = Crusader 4. We convert it to an ordinal scale:

```
rating = (medal − 1) × 5 + star        Herald 1 = 1 … Divine 5 = 35,   Immortal (80) = 36
```

Raw codes are not linear (Herald 5 = 15 and Guardian 1 = 21 are one step apart), so they must not be averaged.
The scale counts stars, the same way OpenDota averages medals. Immortal has no stars and its leaderboard position
is only available as a current value, so all Immortals get one value (36): the scale is censored at the top.

### Filters and sampling

- Ranked matches only (`lobby_type = 7`): no turbo, unranked or custom games. Matches without a result are skipped.
- Period: matches from 2026-08-01 to the collection date. Older matches often have anonymous players
  (`account_id = null`), and rank history only starts around December 2025.
- Focal players: found in recent ranked matches of each medal (`/publicMatches`), at most 2 per match,
  ~15 per medal, public match history with ≥ 5 ranked games in the period. Their list is fixed in
  `data/focal_players.csv`.
- Per focal player: up to 20 ranked matches from the period, drawn in a reproducible pseudo-random order (hash of
  `match_id` and `account_id`). If the player has a rank history, only matches after its first entry are used, so
  `own_rating` is known.
- A row is dropped if fewer than 3 of the 4 teammates or fewer than 3 of the 5 opponents have a known rating. The
  collector stops checking a match as soon as this threshold can no longer be reached (saves requests) and reports
  how many rows were dropped. Every dropped (player, match) pair is logged with its reason in `data/dropped/`
  (`match_id, account_id, start_time, win, loss_streak, reason`; reason = `team_unrated`, `opp_unrated`,
  `not_ranked` or `focal_missing`), so one can check that drops do not depend on the losing streak.

### Known limitations

- True MMR is hidden; medals are a coarse proxy, and the matchmaker balances on MMR.
- Reconstructed ranks lag by up to a few days; rule 2 assumes that OpenDota checked the player's profile after any
  rank change.
- Focal players must have a public match history ("Expose Public Match Data"), which skews towards more engaged
  players. Ratings of other players do not need a public profile.
- Players in a match are not independent of each other, and one focal player contributes up to 20 rows.
- Immortal is a single value (censored scale).

## How to collect

Requirements: Python 3.9+, no extra packages. Every API response is cached in `data/raw_cache/` (git-ignored), so a
run can be stopped at any time and resumed by running the same command again.

```bash
python3 test_collect_matches.py                         # unit tests of the helpers

MODE=discover N_PLAYERS=120 python3 collect_matches.py  # once (Mykola): writes data/focal_players.csv
MODE=discover BATCH=2 N_PLAYERS=192 python3 collect_matches.py  # extension: data/focal_players_b2.csv
SHARD=1/3 python3 collect_matches.py                    # each team member runs their own shard (1, 2, 3)
MODE=merge python3 collect_matches.py                   # joins data/shards/*.csv -> data/dota_matches.csv
```

- Players come in batches: batch 1 (`focal_players.csv`, 120 players, 15 per medal) and batch 2
  (`focal_players_b2.csv`, 192 new players, 24 per medal, none repeated from batch 1). A collect run works through
  the batches in order and writes `data/shards/shard{k}of3.csv` for batch 1 and `b2_shard{k}of3.csv` for batch 2.
- Batch 2 is listed in medal round-robin order (Herald, Guardian, ..., Immortal, Herald, ...), so a shard that is
  stopped early is still balanced across medals. The plan is 4 days of full daily quota per team member.

- Without a key the API allows 60 requests/min and about 3,000 requests/day per IP. The collector waits ~1 s between
  requests, retries with backoff on 429/5xx, and stops cleanly when the daily quota is used up: run it again the
  next day.
- An API key (`export OPENDOTA_API_KEY=...`, never commit it) raises the limit to 300/min; calls above 3,000/day are
  billed by OpenDota.
- Each shard writes a `.csv`, a `_stats.json` and a log of dropped rows in `data/dropped/`; the merge also writes
  `data/dota_matches_dropped.csv`. Collect and merge print a check report
  (rows, players, unique matches, missing ratings, win rate, `loss_streak` and `rating_diff` distributions,
  validation against `average_rank`, 3 match links for a manual check on opendota.com).

## How to analyse

Requirements: `pip install numpy pandas scipy statsmodels matplotlib jupyter`.

```bash
python3 test_history_features.py   # unit tests of the history helpers
python3 history_features.py        # from the local cache, no API requests: adds this machine's rows to
                                   # data/history_features.csv and data/focal_results.csv
jupyter notebook report.ipynb      # the report: every number, figure and test
python3 extra_figures.py           # presentation figures in figures/extra/ (explained in figures/extra/README.md)
```

[report.ipynb](report.ipynb) is the single place where the analysis is done. It reads `data/dota_matches.csv` (or
`data/shards/*.csv` before the merge) and the files written by `history_features.py`, so it needs nobody's local
cache:

- `data/history_features.csv`: per (match, player) the player's long-run win rate (without the 10 games on each
  side of the match), win streak, games in the last 24 hours and the pause before the match;
- `data/focal_results.csv`: the results of every focal player's ranked games since 2024-01-01 in time order, for
  the runs, χ² goodness-of-fit and permutation tests of streaks.

Derived variables: `full_diff = (n_team_rated · team_rating + own_rating) / (n_team_rated + 1) − opp_rating`,
`mate_gap = team_rating − own_rating`, `opp_gap = opp_rating − own_rating`, `after_streak = loss_streak ≥ 3`.
Hypotheses, tests and their reading: [methodology.md](methodology.md) and the notebook itself.

## Older files

Earlier exploratory datasets in `data/` (`ranked_public_matches.csv`, `ranked_match_details.csv`,
`player_match_sequences.csv`, `player_winrate_summary.csv`, `teammate_matchups.csv`, `teammate_prior_winrates.csv`)
and their scripts (`collect_data.py`, `expand_datasets.py`, `enrich_and_collect_teammates.py`,
`fast_teammate_pairs.py`, `boost_teammate_pairs.py`) are described in [DATA_GUIDEBOOK.md](DATA_GUIDEBOOK.md). Their
per-player `rank_tier` values are current ranks, not match-time ranks.
