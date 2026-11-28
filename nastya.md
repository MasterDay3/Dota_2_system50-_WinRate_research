# Nastya: data collection, shard 3 of 3

Hi Nastya! We split the data collection into three equal parts ("shards") because the free OpenDota API allows
only about 3,000 requests per day per computer. Each of us runs the same script on their own machine for their own
third of the players, so together we collect three times faster.

| Who | Shard | Command |
|---|---|---|
| Mykola | 1/3 | `SHARD=1/3 python3 collect_matches.py` (+ finds the players and merges at the end) |
| Maksym | 2/3 | `SHARD=2/3 python3 collect_matches.py` |
| **Nastya (you)** | **3/3** | **`SHARD=3/3 python3 collect_matches.py`** |

Your part: about **40 players × up to 20 matches**, roughly **7,000 API requests**, i.e. about **3 days** of
running the script once a day (or a few hours with an API key). Everything is automatic; your job is to start the
script each day until it reports `complete`, check the report, and push two files.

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
   git checkout main && git pull
   ```
3. Make sure `data/focal_players.csv` exists (Mykola pushes it before we start). If it is missing, run `git pull`
   again or ask Mykola.
4. Run the tests (takes a second, no internet):
   ```bash
   python3 test_collect_matches.py
   ```
   The last line must be `... tests passed`.

## 3. Daily run

macOS / Linux:
```bash
cd Dota_2_system50-_WinRate_research
SHARD=3/3 python3 collect_matches.py
```

Windows (PowerShell):
```powershell
cd Dota_2_system50-_WinRate_research
$env:SHARD="3/3"; py collect_matches.py
```

Windows (cmd):
```bat
set SHARD=3/3
py collect_matches.py
```

What you will see:
```
shard 3/3: 40 focal players x up to 20 matches
player 1/40 123456789: rows so far 17, requests 180, day quota left 2810
...
```

- The script waits ~1 second between requests on purpose (rate limit: 60 per minute). A day's quota takes about
  50 minutes; leave it running.
- Lines like `HTTP 429 ... retry 1 in 2 s` are normal: the script waits and retries by itself.
- When the daily quota is used up it prints `Daily quota reached` and the report says
  `status: PARTIAL ...`. That is expected: **run the same command again the next day** (the quota resets every
  24 hours). It continues where it stopped.
- If it prints `OpenDota kept failing`, the API is having problems: try again in an hour.
- Repeat until the report says `status: complete`.

Optional, faster: with an OpenDota API key (<https://www.opendota.com/api-keys>, needs a payment method; calls above
3,000/day cost about $0.01 per 100) the limit is 300 requests/min. Set it only in your terminal and **never commit
or share it**:
```bash
export OPENDOTA_API_KEY=your_key      # PowerShell: $env:OPENDOTA_API_KEY="your_key"
SHARD=3/3 python3 collect_matches.py
```

## 4. Check the report

At the end of every run the script prints a report. When your shard is `complete`, check:

- `rows kept`: should be around 600–750 (in the pilot 37 of 40 sampled matches passed the filter);
- `overall win rate`: close to 0.5 (roughly 0.45–0.55);
- `missing rating among checked other players`: in the pilot it was 8%; up to ~20% is fine;
- `validation ... average_rank`: correlation `r` should be above 0.95 (pilot: 0.985) and the mean difference within ±0.5 steps (pilot: +0.08);
- open the 3 links printed under `cross-check on opendota.com` and check that the focal account is in the match,
  that `win` matches the winning side of that player, and that `duration` and `party_size` match.
  (Ranks shown on the website are current ranks, so they may differ from ours: that is expected.)

If something looks very different, send the report text to Mykola.

## 5. Push your result

Commit **only** these two files:

```bash
git pull
git add data/shards/shard3of3.csv data/shards/shard3of3_stats.json
git commit -m "chore(core): add collection shard 3 of 3"
git push
```

Do **not** commit `data/raw_cache/` (it is git-ignored and large) or anything containing an API key. You can push a
partial shard in the middle if you like; just push again when it is complete. Mykola then runs
`MODE=merge python3 collect_matches.py` to build `data/dota_matches.csv` from all three shards.

## 6. Troubleshooting

| Problem | Fix |
|---|---|
| `CERTIFICATE_VERIFY_FAILED` (macOS) | the script already uses `/etc/ssl/cert.pem`; if it still fails, run `/Applications/Python 3.x/Install Certificates.command` |
| `data/focal_players.csv not found` | `git pull`; if still missing, ask Mykola |
| `python3: command not found` (Windows) | use `py` instead of `python3` |
| the script stopped / laptop slept | run the same command again; it resumes from the cache |
| `status: PARTIAL` | normal, run again tomorrow |
| `git push` rejected | `git pull --rebase`, then `git push` |
