# Dota_2_system50-_WinRate_research

Statistical research project investigating Dota 2 matchmaking principles, the "50% winrate rule" (weak MMR convergence vs. strong post-streak compensation), and observable "hidden pool" proxies.

## Repository Structure

- [`DATA_GUIDEBOOK.md`](DATA_GUIDEBOOK.md) — Guidebook on Dota 2 data sources, observable vs. server-side hidden variables, fallacy/bias guards, and full variable dictionary. Section 4 specifies Collection v2 (datasets for the two report hypotheses: streak independence and teammate/opponent prior win rates).
- [`statement.txt`](statement.txt) — Project requirements and statistical methods guideline.
- `data/` — Ready-to-analyze ranked Dota 2 datasets collected from the OpenDota API (`lobby_type = 7`, `game_mode = 22`, `duration > 600`s):
  - `ranked_public_matches.csv` (20,000 rows × 11 cols): Cross-sectional ranked matches across all skill brackets.
  - `ranked_match_details.csv` (326 rows × 26 cols): Stratified match details (`rank_diff`, `radiant_rank_std`, `dire_rank_std`, `party_imbalance`, `anon_diff`, `any_leaver`).
  - `player_match_sequences.csv` (10,568 rows × 24 cols): Chronological ranked histories for 31 players (ranks 12–72), including `entering_streak`, `prior20_winrate`, `prior10_winrate`, `minutes_since_prev_match`, and `kda`.
  - `player_winrate_summary.csv` (31 rows × 15 cols): Per-player summary statistics (`winrate`, `max_win_streak`, `max_loss_streak`, `avg_kda`, `abandon_count`).
  - `teammate_matchups.csv` (141 rows × 26 cols): Non-party teammate in-match performance paired with focal player's `focal_prior20_wr` and `focal_entering_streak`.
  - `teammate_prior_winrates.csv` (24 rows × 17 cols): Non-party teammate pairs where both players have ≥10 public prior ranked games strictly before `start_time`.
- Collection scripts:
  - [`collect_data.py`](collect_data.py)
  - [`expand_datasets.py`](expand_datasets.py)
  - [`enrich_and_collect_teammates.py`](enrich_and_collect_teammates.py)
  - [`fast_teammate_pairs.py`](fast_teammate_pairs.py)
  - [`boost_teammate_pairs.py`](boost_teammate_pairs.py)
