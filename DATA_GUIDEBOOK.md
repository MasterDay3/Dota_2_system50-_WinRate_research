# Dota 2 Matchmaking & "Hidden Pool" Statistical Study — Data Collection Guidebook

## 1. Scientific Framing & What Is Actually Observable

Before collecting data, a researcher must distinguish between **what Valve's servers know** and **what is publicly observable**:

| Matchmaking Variable | Status | Where / How Observable |
|---|---|---|
| **Behavior Score & Comm Score (0–12,000)** | Hidden | Server-side only (`dota_gcmessages_server.proto`). Not in any public API or replay. (A player can only view their *own* score in-game or via Steam GCPD). |
| **"Hidden Pool" / "Smurf Pool" Flag** | Hidden | Internal matchmaker state. Never exposed in public APIs. |
| **Exact Numerical MMR** | Hidden | Replaced in public APIs by `rank_tier` (e.g., `51` = Legend 1). |
| **Win/Loss Outcomes (`radiant_win`, `player_slot`)** | **Observable** | OpenDota `/publicMatches`, `/matches/{id}`, `/players/{id}/matches`, `/explorer`, STRATZ, Steam Web API. |
| **Rank Medal (`rank_tier`, `avg_rank_tier`)** | **Observable** | OpenDota `/publicMatches`, `/matches/{id}`, `/explorer` (`public_matches`). |
| **Abandons & Disconnects (`leaver_status`)** | **Observable** | OpenDota `/matches/{id}` and `/players/{id}/matches` (`0`=none, `1`=dc, `2`=dc too long, `3`=abandoned, `4`=AFK). |
| **Party Composition (`party_id`, `party_size`)** | **Observable** | OpenDota `/matches/{id}`, `/players/{id}/matches`, STRATZ. |
| **Match Metadata (`duration`, `start_time`, `cluster`, `lobby_type`, `game_mode`)** | **Observable** | All public match APIs. |
| **Account Privacy (`account_id` is `null` or empty history)** | **Observable** | Indicates players with "Expose Public Match Data" turned OFF. |

### Avoiding Logical Fallacies & Statistical Pitfalls
1. **Regression to the Mean:** After an extreme win streak (skill + positive luck), subsequent matches naturally regress toward the player's true win probability ($\sim 50\%$ at equilibrium MMR). Regression to the mean is **not** evidence of a "loser's queue."
2. **Clustering Illusion & Gambler's Fallacy:** In $N=100$ independent fair coin flips ($p=0.5$), the probability of a streak of $\ge 6$ consecutive losses (or wins) is $>80\%$. Streaks happen naturally in i.i.d. Bernoulli trials.
3. **Observability Gap:** Because Behavior Score and Hidden Pool flags are unobservable, we **cannot** directly regress winrate on Behavior Score using public data. Instead, we test **falsifiable, observable implications** of "hidden pool" / "forced 50%" claims (e.g., serial dependence of win/loss sequences, post-streak abandon/leaver spikes, or pre-match predictability of outcomes).
4. **Confounders:** Psychological tilt/fatigue (within-player state after losses), Radiant vs. Dire map asymmetry, time-of-day queue pool size, party vs. solo, and hero experimentation can all create apparent clustering without any algorithmic "hidden pool."
5. **Selection Bias:** Valve's "Expose Public Match Data" defaults to OFF. Publicly trackable players skew higher-MMR and more competitive. Stratifying across `avg_rank_tier` brackets and reporting this limitation is essential.

---

## 2. Ways of Getting Data (Ranked by Feasibility for This Project)

### Option A: Live Collection via OpenDota REST API + SQL `/explorer` (Recommended — Implemented Now)
- **URL:** `https://api.opendota.com/api/explorer` and `https://api.opendota.com/api/matches/{id}`, `/players/{id}/matches`
- **Auth:** None required for free tier (60 requests/min, 50,000 requests/month).
- **Why it's best:**
  - Current patch data (unlike 2016–2020 Kaggle dumps).
  - `/explorer` allows fast SQL queries on `public_matches` filtered to **Ranked All Pick** (`lobby_type = 7`, `game_mode = 22`, `duration > 600`) across all rank tiers.
  - `/players/{account_id}/matches` gives longitudinal chronological win/loss sequences for individual players (required for testing serial independence / runs test / Markov transitions).
  - `/matches/{match_id}` gives player-level `leaver_status`, `party_size`, `rank_tier`, and anonymous player counts.

### Option B: Existing Static Datasets (Good as Backup / Large-N Cross-Sectional Checks)
1. **Kaggle — "Dota 2 drafts, 500k games, with results"** (`koki25rus/dota-2-drafts-500k-games-with-results`): 500k matches with `avg_mmr`, `num_mmr`, `duration`, `radiant_win`. *Limitation:* 2017–2018 era, no `account_id`, no `leaver_status`.
2. **Kaggle — "Dota 2 Matches"** (`devinanzelmo/dota-2-matches`): 50k matches with `leaver_status`, `chat.csv`, `account_id`. *Limitation:* 2015–2016 (pre-7.00), no MMR/rank.
3. **UCI — "Dota2 Games Results"** (ID 367): 102,944 games, clean CSV, hero picks + cluster + mode. *Limitation:* 2-hour window in 2016, no duration/MMR/player IDs.
4. **Academic Torrents — OpenDota March 2016 Dump**: 1.19B matches (~700 GB). *Limitation:* Huge storage/compute, 2016 patch.
5. **HuggingFace / Zenodo Pro Datasets** (`Game-Oracle`, `Live Match Snapshots 2023–2026`): Pro tournaments only—**not** suitable for studying public matchmaking.

### Option C: STRATZ GraphQL API (`api.stratz.com/graphql`)
- **Auth:** Free Bearer token (requires Steam login on `stratz.com`), `User-Agent: STRATZ_API` header. ~2,000 calls/hour, ~10,000/day.
- **Unique Advantage:** Exposes `imp` (Individual Match Performance) and heuristic `smurfFlag`.
- **Use case:** Great extension if you want to add smurf-heuristic or IMP features later.

### Option D: Official Steam Web API (`IDOTA2Match_570`) & Dotabuff
- **Steam Web API:** Requires Steam API key; `GetMatchDetails` frequently suffers intermittent 500s after patches; `GetMatchHistory` is heavily restricted by privacy.
- **Dotabuff:** Explicitly prohibits scraping in ToS and blocks automated requests via Cloudflare WAF. **Do not use.**

---

## 3. Recommended Statistical Hypotheses & Ready-to-Use Collected Datasets

`statement.txt` requires real-world data, descriptive statistics (mean, spread, skewness, kurtosis), visualizations (histograms, scatterplots), and **two hypotheses** tested with course methods.

All required data has been collected into `data/` from OpenDota (filtered to Ranked All Pick: `lobby_type = 7`, `game_mode = 22`, `duration > 600`s):

| File | Rows | Scope | Key Variables | What You Can Calculate |
|---|---:|---|---|---|
| `data/ranked_public_matches.csv` | 20,000 | Cross-sectional recent ranked matches (ranks 11–75) | `match_id`, `radiant_win`, `duration`, `duration_min`, `start_time`, `avg_rank_tier`, `num_rank_tier`, `cluster`, `rank_bracket` | Duration distribution fitting (KS / $\chi^2$ GOF), linear regression (`duration_min ~ avg_rank_tier`), Radiant vs. Dire winrate across rank tiers & server clusters, Logit baseline |
| `data/ranked_match_details.csv` | 326 | Stratified sample across Low (84), Mid (88), High (80), Very High (74) | `rank_diff`, `radiant_rank_std`, `dire_rank_std`, `party_imbalance`, `radiant_leavers`, `dire_leavers`, `any_leaver`, `radiant_anon_count`, `dire_anon_count`, `anon_diff`, `radiant_score`, `dire_score`, `duration_min`, `rank_bracket` | Logit classification with 70/30 train/test split (`radiant_win ~ rank_diff + party_imbalance + anon_diff`), two-sample $t$-tests on rank spread/abandons/kills, Row 4 context check |
| `data/player_match_sequences.csv` | 10,568 | Chronological ranked sequences for 31 players (ranks 12–72; 119–500 games each) | `account_id`, `approx_rank_tier`, `rank_bracket`, `match_id`, `start_time`, `match_year`, `duration`, `is_radiant`, `win`, `prev_win`, `entering_streak`, `prior20_winrate`, `prior20_n`, `prior10_winrate`, `minutes_since_prev_match`, `kda`, `kills`, `deaths`, `assists`, `leaver_status`, `party_size` | Row 2 (Runs test), Row 3 ($P(\text{win} \mid k \text{ wins})$ & $\chi^2$ Markov independence), post-streak $t$-tests controlling for `minutes_since_prev_match` (tilt vs. fresh queue) & `prior20_winrate` |
| `data/player_winrate_summary.csv` | 31 | Player-level summary table derived from `player_match_sequences.csv` | `account_id`, `approx_rank_tier`, `rank_bracket`, `n_matches`, `wins`, `losses`, `winrate`, `radiant_share`, `avg_duration_min`, `avg_kda`, `abandon_count`, `max_win_streak`, `max_loss_streak`, `latest_prior20_wr`, `pct_quick_requeue_10m` | Testing the "50% rule" (mean/std/skewness/kurtosis of player winrates vs Binomial($N, 0.5$)), linear regression (`winrate ~ approx_rank_tier` or `avg_kda`), streak extremes |
| `data/teammate_matchups.csv` | 141 | Recent matches from the 31 focal players with non-party teammates' in-match metrics (Low: 83, Mid: 31, High: 17, Very High: 10) | `focal_prior20_wr`, `focal_entering_streak`, `focal_win`, `focal_party_size`, `n_nonparty_teammates`, `teammate_avg_kda`, `teammate_min_kda`, `teammate_avg_deaths`, `teammate_max_deaths`, `teammate_avg_gpm`, `teammate_leavers`, `teammate_avg_rank`, `opp_avg_kda`, `opp_avg_gpm`, `opp_leavers`, `opp_avg_rank`, `rank_bracket` | Tests whether high `focal_prior20_wr` / win streaks cause weaker matched teammates (lower `teammate_avg_kda`, `teammate_avg_gpm`, `teammate_avg_rank`, or more `teammate_leavers`) excluding party friends |
| `data/teammate_prior_winrates.csv` | 24 | Non-party teammate pairs where both players have $\ge 10$ public prior ranked matches strictly before `start_time` (Low: 13, Mid: 7, High: 3, Very High: 1) | `focal_prior20_wr`, `teammate_prior20_wr`, `teammate_prior_n`, `focal_rank_tier`, `teammate_rank_tier`, `match_avg_rank_tier`, `rank_bracket`, `teammate_match_kda`, `teammate_leaver_status` | Direct Row 1 test (`corr(focal_prior20_wr, teammate_prior20_wr)` controlling for rank, with zero outcome leakage & zero party confounding) |

### Key Project Hypotheses You Can Test Directly
1. **Hypothesis 1 — "Loser's Queue / Forced 50%" (Serial Independence & Streak Effects):**
   - *Pearson's $\chi^2$ Test of Independence:* Cross-tabulate `prev_win` vs. `win` (both pooled and per-player to avoid Simpson's paradox).
   - *Wald–Wolfowitz Runs Test:* Test per-player chronological `win` sequences for non-random clustering or forced alternation.
   - *Two-Sample $t$-test:* Compare `win`, `kda`, or `duration` when `entering_streak >= 3` ($n=1{,}285$) vs. `entering_streak <= -3` ($n=1{,}484$).
2. **Hypothesis 2 — Match Outcome Predictability & Structural Factors:**
   - *Logit Classification (70/30 train/test split):* Predict `radiant_win` from lobby features (`rank_diff`, `party_imbalance`, `anon_diff`) in `ranked_match_details.csv` or (`avg_rank_tier`, `cluster`) in `ranked_public_matches.csv`.
   - *Linear Regression / Distribution Fitting:* Test `duration ~ avg_rank_tier` or fit Log-Normal / Gamma distributions to `duration` in `ranked_public_matches.csv`.

---

## 4. Collection v2 — Datasets for the Two Report Hypotheses

The intermediate report fixes two hypotheses:

- **Test 1:** given a player's rank, match outcomes are independent of their recent win/loss streak.
- **Test 2:** within the same rank bracket, the average prior win rate of a player's **non-party teammates** does not depend on that player's recent streak. H1 is one-sided: players on win streaks get weaker teammates. **Opponents** are collected too, as a within-match control and a placebo.

The current files cannot support Test 2: `teammate_prior_winrates.csv` has only 24 pairs. Test 1 is also limited: it has 31 players, 18 of them Low, and games back to 2015. Collection v2 produces the three datasets below.

### 4.1 Collection Flow

```
focal players with full ranked history
   │  pick their 2025–2026 matches, stratified by entering_streak × rank_bracket
   ▼
/matches/{match_id}  ──► 10 players: account_id (null = anonymous), party_id, player_slot, leaver_status
   │  for every other public player in the match (teammates and opponents)
   ▼
/players/{account_id}/matches?lobby_type=7  ──► full ranked history (one call per account, cached)
   ├──► prior-20 win rate strictly before the match start_time  → Test 2
   └──► the history itself becomes a new player sequence        → Test 1 (no extra calls)
```

Each public teammate or opponent history is downloaded anyway to compute their prior win rate. Reusing it as a new player sequence grows and rebalances the Test 1 sample at no extra API cost.

### 4.2 Common Rules

| Rule | Value |
|---|---|
| Match filter | `lobby_type = 7` (Ranked), `game_mode = 22` (All Pick), `duration > 600` s |
| Period | `start_time` in 2025-01-01 … collection date (current patches only; configurable) |
| Rank control | `average_rank` = match average rank tier **at the time of the match** (returned by `/players/{id}/matches`, verified 2026-11-26) |
| `rank_bracket` | from `average_rank`: Low (10–29), Mid (30–49), High (50–69), Very High (70+) |
| `win` | `1` if (`player_slot < 128`) == `radiant_win`, else `0` |
| `entering_streak` | signed length of the run of identical results immediately **before** the match (`+3` = three wins in a row, `−2` = two losses, `0` = no prior game) |
| Prior win rate | `prior20_wr` = win rate over the player's last ≤20 ranked games with `start_time` **strictly before** the match (the match itself is never included: no outcome leakage); `prior_n` = number of those games |
| Eligible teammate/opponent | public `account_id` and `prior_n ≥ 10` |
| Party exclusion | teammates sharing the focal player's `party_id` are excluded (friends are chosen, not matched). Opponents are kept regardless of party; their party size is recorded |

### 4.3 `data/player_match_sequences.csv` (v2) — Test 1

**One row = one ranked game of one player**, sorted by `account_id`, `start_time`.

| Column | Source | Meaning |
|---|---|---|
| `account_id` | API | player |
| `match_id`, `start_time` | API | game and its Unix start time |
| `win` | derived | 1 = player won |
| `is_radiant` | derived from `player_slot` | side (control: Radiant wins ~52.8%) |
| `party_size` | API | 1 = solo queue |
| `leaver_status` | API | 0 = none; abandoned games can be excluded |
| `duration` | API | seconds |
| `average_rank`, `rank_bracket` | API / derived | match rank at game time |
| `entering_streak` | derived | streak before this game |
| `prior20_winrate`, `prior20_n` | derived | form before this game |
| `source` | derived | `seed` (original focal players) or `discovered` (teammate/opponent history) |

### 4.4 `data/match_players_raw.csv` — Audit Table

**One row = one other player (teammate or opponent) in one focal match.** A match has up to 9 rows. This is an intermediate table: every per-match average in 4.5 can be traced back to it.

| Column | Meaning |
|---|---|
| `match_id`, `focal_account_id` | focal match and player |
| `other_account_id` | the other player (`null` if anonymous) |
| `role` | `teammate` or `opponent` |
| `same_party_as_focal` | teammates only; `True` rows are excluded from averages |
| `party_size` | the other player's party size |
| `prior_n`, `prior20_wr` | the other player's history strictly before the match |
| `leaver_status` | in this match |
| `eligible` | public, not in focal's party (teammates), `prior_n ≥ 10` |

### 4.5 `data/focal_match_teammates.csv` — Test 2 (unit of analysis = match)

**One row = one focal match** with at least one eligible teammate **and** at least one eligible opponent. The unit is the match, not the individual teammate. Teammates in one match were selected by the same matchmaking decision, so they are not independent observations.

| Column | Role in analysis | Meaning |
|---|---|---|
| `match_id`, `start_time`, `focal_account_id` | id | |
| `focal_entering_streak` | **X** | focal streak before the match |
| `teammate_prior20_wr_mean` | **Y** (main) | mean `prior20_wr` of eligible non-party teammates |
| `opponent_prior20_wr_mean` | placebo Y | mean `prior20_wr` of eligible opponents |
| `wr_diff` | robustness Y | `teammate_prior20_wr_mean − opponent_prior20_wr_mean` (rank, region, time and patch cancel within the match) |
| `match_avg_rank`, `rank_bracket` | control | match rank at game time |
| `focal_prior20_wr` | control | focal player's overall form |
| `focal_party_size`, `focal_is_radiant`, `focal_win` | control / descriptive | |
| `n_nonparty_teammates`, `n_public_teammates`, `n_valid_teammates` | quality | how many teammates enter the mean (0–4) |
| `n_public_opponents`, `n_valid_opponents` | quality | how many opponents enter the mean (0–5) |

**Planned models.**
- Main: `teammate_prior20_wr_mean ~ focal_entering_streak + match_avg_rank`, with a one-sided t-test of the streak slope (H1: β < 0).
- Supporting: a one-sided Welch t-test of streak ≥ +3 vs. the rest, run per bracket.
- Robustness: the same regression with `wr_diff` as Y.
- Placebo: the same regression with `opponent_prior20_wr_mean` as Y.

### 4.6 Sampling and Budget

- **Stratified by X.** Target ≈200 focal matches each with `entering_streak ≥ +3`, `≤ −3`, and in between, spread across rank brackets. Sampling on the regressor does not bias the slope and raises power. For reference, detecting a 3 p.p. difference in prior win rate (SD ≈ 0.11) needs ≈200 matches per group.
- **Yield.** Earlier collection gave ≈0.17 eligible teammate pairs per match, because many accounts are anonymous. Requiring both an eligible teammate and an eligible opponent lowers the yield further, so roughly 2,500–3,500 focal matches must be processed.
- **Requests.** About 1 call per match plus 1 call per new public account, roughly 10,000–14,000 calls in total. Anonymous players cost nothing. Every account history is cached and reused.
- **Rate limits.** The free tier allows 60 requests/min. Response headers observed on 2026-11-26 show a daily quota of ≈3,000 (`x-rate-limit-remaining-day`). Without an API key, collection takes **≈4–5 days** of daily runs, so the collector must be resumable: it persists the cache and progress after every request. An API key removes this bottleneck.
