# Extra figures: rating, losing streaks and form

Made by [`extra_figures.py`](../../extra_figures.py):

```bash
pip install matplotlib numpy pandas statsmodels
python3 extra_figures.py
```

Data:
- **rated matches** from `data/dota_matches.csv` (or `data/shards/*.csv` before the merge);
- **full ranked histories since 2024** of all focal players from `data/focal_results.csv` (written by
  `history_features.py`), for figures 3 and 4. No local cache is needed.

On every figure the bars or lines around a dot show the 95% confidence interval. The tests behind the figures and
their exact numbers are in [report.ipynb](../../report.ipynb).

## Main message

A losing streak is followed by a lower win rate than the rating difference predicts, but the figures do not show a
"loser queue": the results of a player cluster in **both** directions (form), and the matchmaker balances the teams
on hidden MMR, so medal differences decide little.

| # | Figure | What it shows |
|---|---|---|
| 1 | [Rating and outcome](1_rating_diff.png) | teams are balanced, so rating differences decide little (+2 stars ≈ 59% wins) |
| 2 | [Losing streak](2_loss_streak.png) | nothing after 1–2 losses, a lower win rate from the third loss on |
| 3 | [Form](3_momentum.png) | after losing streaks a player is below their own level, after winning streaks above it |
| 4 | [Streaks vs chance](4_streaks_vs_chance.png) | long streaks of **both** kinds are more frequent than in shuffled histories |
| 5 | [Match duration](5_duration.png) | lost matches after a streak end ~3–4 min sooner (exploratory) |
| 6 | [Rating by rank group](6_rating_by_tier.png) | at Divine–Immortal the rating hardly predicts the outcome |

## 1. Teams are balanced, so rating differences decide little

![](1_rating_diff.png)

Matches grouped by the rating difference of the teams in medal stars (my team minus the opponents). The win rate
rises with the difference, but slowly: even a team 2+ stars stronger wins only ~59%. The matchmaker balances the
teams on hidden MMR, so the medal differences we see are small and partly measurement noise. A weak slope is a sign
of balanced matches, not by itself a sign of "other factors".

## 2. The win rate drops from the third loss in a row

![](2_loss_streak.png)

Win rate by the number of losses in a row before the match. After 0–2 losses it is ~50–52%, from the third loss on
it is lower. The groups 4 and 5+ are small, so their intervals are wide. This shape was seen in the data, so the
report's planned test (H1) uses the streak length itself, and "3+" is an illustration.

## 3. Form: results cluster in both directions

![](3_momentum.png)

For every game of a player's history we compare the result with **their own level in that period**: their win
rate within ±60 games around it, without the 10 nearest. This removes both the differences between players and
slow changes of skill.

- If games were independent, all dots would lie at zero.
- If the rating "pulled players back to 50%" (stronger opponents after wins), the dots after win streaks would be
  below zero.
- In fact the dots rise from left to right on both sides: after 5+ losses a player wins ~5 pp less often than their
  level, after 5+ wins ~4 pp more often.

So the effect is not only about losses: players have good and bad periods ("form"), and the rating follows them
with a delay. Tilt may be part of it, but it is not needed to explain the picture.

## 4. Long streaks of both kinds are more frequent than chance

![](4_streaks_vs_chance.png)

A permutation test. We shuffled each player's results 200 times (the same numbers of wins and losses, in random
order) and counted the streaks of 5+ equal results. Light bars shuffle the whole history; dark bars shuffle only
within blocks of 20 consecutive games, which keeps slow changes of skill, so what remains is short-range
dependence. In every case the real histories have more long streaks than all shuffles (p ≤ 0.005), and long **win**
streaks are over-represented at least as much as long losing streaks. The report adds a runs test (Wald–Wolfowitz)
and a χ² goodness-of-fit test against the geometric law, with the same conclusion.

## 5. Lost matches after a streak end sooner

![](5_duration.png)

Mean match duration. After 3+ losses in a row, **lost** matches end ~3–4 minutes sooner; won matches do not. The
team collapses or gives up earlier. Abandons are rare and do not explain it. p is from the regression
`duration ~ after3 × win + rating_diff` with standard errors clustered by player; it is one of several exploratory
tests, so it is a hint rather than a finding.

## 6. At the top, rating says little

![](6_rating_by_tier.png)

The effect of +1 star of rating difference (logit coefficient), separately for three rank groups. At
Herald–Crusader and Archon–Legend the rating predicts the outcome, at Divine–Immortal hardly: all Immortals share one
value (36), so the rating cannot tell their teams apart. This is a **limitation of the method**: the rating control
in H1 is weaker for these ranks (the report checks H1 without Immortals).

## Caveats

- The figures show associations, not causes. What lies behind form (skill changes, tilt, the party a player plays
  with) cannot be told apart from these data.
- Figures 3 and 4 use the full histories of 312 focal players since 2024 (~300,000 games), not only the sampled
  matches.
