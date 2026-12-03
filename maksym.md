# Maksym: data collection, shard 2 of 3

Hi Maksym! We split the data collection into three equal parts ("shards") because the free OpenDota API allows
only about 3,000 requests per day per computer. Each of us runs the same script on their own machine for their own
third of the players, so together we collect three times faster.

| Who | Shard | Command |
|---|---|---|
| Mykola | 1/3 | `SHARD=1/3 python3 collect_matches.py` (+ finds the players and merges at the end) |
| **Maksym (you)** | **2/3** | **`SHARD=2/3 python3 collect_matches.py`** |
| Nastya | 3/3 | `SHARD=3/3 python3 collect_matches.py` |

Your part has two batches of players, and the same command does both, one after the other:

| Batch | Players file | Your players | Requests | Output |
|---|---|---|---|---|
| 1 (base) | `data/focal_players.csv` | 40 | ~6,200 | `data/shards/shard2of3.csv` |
| 2 (extension) | `data/focal_players_b2.csv` | 40 of 64 (update below) | ~6,200 | `data/shards/b2_shard2of3.csv` |

One player costs about 155 requests, and the free limit is about 3,000 requests per day. **Plan: for the next 4 days,
run the script every day until it stops with `Daily quota reached`, i.e. use your whole daily limit each day.** When
batch 1 is complete, the same run moves on to batch 2 by itself. Batch 2 players are mixed across all medals, so if
it is not finished after 4 days, that is fine: what you collected is still balanced. Push your files at the end of
every day.

**Update (Dec 1):** Mykola finished his shard and now collects the **last 24 players of your batch 2** (file `data/shards/b2_shard2of3_tail24.csv`). After `git pull` your run skips them automatically and prints `the last 24 players of this shard are collected by a helper`, so your batch 2 is complete at 40 players. Nothing else changes.

**Update (Dec 3): your collection is done. One last run, then you are finished.**

- Your batch 1 (40 players) and your part of batch 2 (its first 26 players) are complete. The other 38
  players of your batch 2 are in `data/shards/b2_shard2of3_tail38.csv` (Mykola is still collecting them; it may take until Dec 4). **After the steps below do not
  run the collection again.**
- The collector now also records where each rank comes from, abandons and the dropped matches. One run rebuilds your
  files with these columns **from your cache** (`data/raw_cache/`), so it makes no requests (or only a few).
- We now work on the **`dev`** branch: the new code and the report are there.

macOS / Linux:
```bash
cd Dota_2_system50-_WinRate_research
git stash                               # only if git says you have local changes; the rebuild recreates your files
git fetch
git checkout dev
git pull
python3 test_collect_matches.py         # last line: "... tests passed"
SHARD=2/3 python3 collect_matches.py
python3 history_features.py
git add data/shards/shard2of3.csv data/shards/shard2of3_stats.json
git add data/shards/b2_shard2of3.csv data/shards/b2_shard2of3_stats.json
git add data/dropped/ data/history_features.csv data/focal_results.csv
git commit -m "chore(core): rebuild shard 2 of 3 with rank sources, abandons and dropped rows"
git push
```

Windows (PowerShell): the same, with these three lines instead of the `python3` ones:
```powershell
py test_collect_matches.py
$env:SHARD="2/3"; py collect_matches.py
py history_features.py
```

Check before pushing:
- batch 1 report: `40 focal players`, `status: complete`, `requests this run: 0` (or close to 0);
- batch 2 report: `(the last 38 players of this shard are collected by a helper: skipped)`, `26 focal players`,
  `status: complete`, requests close to 0;
- `history_features.py` prints `loss_streak mismatches among added: 0`;
- `git status` shows new files in `data/dropped/` (`shard2of3.csv`, `b2_shard2of3.csv`).

If the run starts downloading (many lines like `player 3/40 ...` that take minutes, `requests` in the hundreds),
stop it with Ctrl+C and write to Mykola: your cache is probably gone, and he will rebuild your files instead.

## 1. What we collect and why

Research question: is a ranked match outcome explained only by the rating difference between the teams, or does a
losing streak before the match also matter? Details: [methodology.md](methodology.md); dataset description:
[README.md](README.md).

For each player in your shard the script:

1. downloads the player's full ranked match history (`/players/{id}/matches?lobby_type=7`) and computes
   `loss_streak` = number of losses in a row right before each match;
2. picks up to 20 of their ranked matches since 2026-08-01 (reproducible pseudo-random order);
3. for each match downloads the 10 players (`/matches/{id}`) and the rank history of every teammate and opponent
   (`/players/{id}/ratings`), and reconstructs each player's rank **at the time of the match**;
4. writes one row per (player, match): `win`, `own_rating`, `team_rating`, `opp_rating`, `rating_diff`,
   `loss_streak`, `party_size`, ...

Why rank history instead of the rank shown in the match: OpenDota shows players' **current** ranks in old matches.
Winners move up after a match, so current ranks would leak the result into our variables.

You do not need to change anything in the code. Every answer from the API is saved to `data/raw_cache/`, so you can
stop the script at any time (Ctrl+C, closing the laptop, losing Wi-Fi) and simply run the same command again:
nothing is downloaded twice.

## 2. One-time setup

1. Install **Python 3.9 or newer** (no extra packages needed). Check: `python3 --version` (Windows: `py --version`).
2. Get the repository:
   ```bash
   git clone https://github.com/MasterDay3/Dota_2_system50-_WinRate_research.git
   cd Dota_2_system50-_WinRate_research
   git checkout dev && git pull
   ```
3. Make sure `data/focal_players.csv` exists. `data/focal_players_b2.csv` (batch 2) appears after Mykola pushes it;
   until then the script simply stops after batch 1.
4. Run the tests (takes a second, no internet):
   ```bash
   python3 test_collect_matches.py
   ```
   The last line must be `... tests passed`.

## 3. Daily run (every day for 4 days)

Always `git pull` first: it brings the batch 2 player list and any fixes.

macOS / Linux:
```bash
cd Dota_2_system50-_WinRate_research
git pull
SHARD=2/3 python3 collect_matches.py
```

Windows (PowerShell):
```powershell
cd Dota_2_system50-_WinRate_research
git pull
$env:SHARD="2/3"; py collect_matches.py
```

Windows (cmd):
```bat
cd Dota_2_system50-_WinRate_research
git pull
set SHARD=2/3
py collect_matches.py
```

What you will see:
```
batch 1, shard 2/3: 40 focal players x up to 20 matches
player 1/40 123456789: rows so far 17, requests 180, day quota left 2810
...
batch 2, shard 2/3: 40 focal players x up to 20 matches
...
```

Batch 1 players that are already done are read from the cache in seconds (`requests 0`), so do not worry when the
same players scroll by again each day.

- The script waits ~1 second between requests on purpose (rate limit: 60 per minute). A day's quota takes about
  50 minutes; leave it running.
- Lines like `HTTP 429 ... retry 1 in 2 s` are normal: the script waits and retries by itself.
- When the daily quota is used up it prints `Daily quota reached` and the report says
  `status: PARTIAL ...`. That is expected: **run the same command again the next day** (the quota resets every
  24 hours). It continues where it stopped.
- If it prints `OpenDota kept failing`, the API is having problems: try again in an hour.
- Repeat every day for 4 days, or until the run ends with `all batches complete: shard 2/3 is done`.

Optional, faster: with an OpenDota API key (<https://www.opendota.com/api-keys>, needs a payment method; calls above
3,000/day cost about $0.01 per 100) the limit is 300 requests/min. Set it only in your terminal and **never commit
or share it**:
```bash
export OPENDOTA_API_KEY=your_key      # PowerShell: $env:OPENDOTA_API_KEY="your_key"
SHARD=2/3 python3 collect_matches.py
```

## 4. Check the report

At the end of every run the script prints a report for each batch. Check it at least once per batch:

- `rows kept`: about 15–16 per player processed (batch 1 complete: ~600–750; batch 2 complete: ~600–650);
- `overall win rate`: close to 0.5 (roughly 0.45–0.55);
- `missing rating among checked other players`: in the pilot it was 8%; up to ~20% is fine;
- `validation ... average_rank`: correlation `r` should be above 0.95 (pilot: 0.985) and the mean difference within ±0.5 steps (pilot: +0.08);
- open the 3 links printed under `cross-check on opendota.com` and check that the focal account is in the match,
  that `win` matches the winning side of that player, and that `duration` and `party_size` match.
  (Ranks shown on the website are current ranks, so they may differ from ours: that is expected.)

If something looks very different, send the report text to Mykola.

## 5. Push your result

At the end of **every** day, commit **only** your shard files (`shard2of3.*` and, once it exists, `b2_shard2of3.*`):

```bash
git pull
git add data/shards/shard2of3.csv data/shards/shard2of3_stats.json
git add data/shards/b2_shard2of3.csv data/shards/b2_shard2of3_stats.json   # once batch 2 has started
git commit -m "chore(core): update collection shard 2 of 3"
git push
```

Do **not** commit `data/raw_cache/` (it is git-ignored and large) or anything containing an API key. Partial files
are fine: each push replaces the previous version. After the 4 days Mykola runs
`MODE=merge python3 collect_matches.py` to build `data/dota_matches.csv` from all shards of all batches.

## 6. Troubleshooting

| Problem | Fix |
|---|---|
| `CERTIFICATE_VERIFY_FAILED` (macOS) | the script already uses `/etc/ssl/cert.pem`; if it still fails, run `/Applications/Python 3.x/Install Certificates.command` |
| `data/focal_players.csv not found` | `git pull`; if still missing, ask Mykola |
| `python3: command not found` (Windows) | use `py` instead of `python3` |
| the script stopped / laptop slept | run the same command again; it resumes from the cache |
| `status: PARTIAL` | normal, run again tomorrow |
| run stops after batch 1 with `all batches complete (1)` | batch 2 list not pushed yet: `git pull` later and run again |
| `git push` rejected | `git pull --rebase`, then `git push` |
