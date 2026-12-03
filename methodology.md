# Matchmaking and Losing Streaks in Dota 2: Methodology

**Team:** Anastasiia Lem, Maksym Shkunda, Mykola Zabulskyi

## Instructor feedback (and what we do about it)

- "We get stomped" may be explained simply by a low rating → we test whether there is an effect **beyond** rating.
- Does anything matter, or only rating → H1 (logistic regression).
- Hypotheses with clearly defined variables → see the variable list below.
- Plot the distributions first, then formulate hypotheses.
- Blue/red team (Radiant/Dire) is not needed → removed.
- Look at the opponents: who is being matched, the teammates or the opponents → H2-B and E3 below.

## Goal

Is the outcome of a ranked match explained only by the rating difference between the teams, or does a losing
streak before the match also matter? Does the system build fair teams after a losing streak ("loser queue")?

## Data

Source: OpenDota API (<https://docs.opendota.com>), ranked matches only (`lobby_type = 7`).
One observation = one match from one player's point of view. How the data are collected: [README.md](README.md).

| Variable | Description |
|---|---|
| `win` | 0/1, match outcome for the player |
| `own_rating` | the player's rank at match time, 1 (Herald 1) … 36 (Immortal), one step = one star |
| `team_rating` | mean rating of the 4 teammates (excluding the player) |
| `opp_rating` | mean rating of the 5 opponents |
| `rating_diff` | `team_rating − opp_rating` |
| `full_diff` | `(n_team_rated · team_rating + own_rating) / (n_team_rated + 1) − opp_rating`: the player counted in their team |
| `loss_streak` | number of consecutive losses **before** the match |
| `after_streak` | 1 if `loss_streak ≥ 3` |

**Limitation:** true MMR is not public. In OpenDota match details, `rank_tier` is the player's **current** rank,
not their rank at the time of the match. We therefore reconstruct each player's rank at match time from their
rank-change history (details in [README.md](README.md)). Where the history is empty we use the current rank, which
may be months old: noise, not a leak of the result.

## Plots (descriptive analysis)

1. Histograms of `own_rating`, `rating_diff` and `loss_streak`: center, spread, skewness, kurtosis, outliers.
2. Scatterplot of `opp_rating` vs `team_rating` with the line y = x.
3. Win rate by `rating_diff` intervals and by `loss_streak`, with 95% intervals.
4. Mean `mate_gap`, `opp_gap`, `full_diff` by the player's medal (sampling artifact, see notes).

## H1: the outcome is determined by rating only

Logistic regression (= logit model), planned before the analysis:

```
log( P(win) / (1 - P(win)) ) = b0 + b1*rating_diff + b2*loss_streak
```

- **H0:** b2 = 0 (a losing streak adds nothing beyond rating)
- **H1:** b2 ≠ 0

Explanation:
- The left-hand side is the log of the odds (log-odds). Odds = P/(1−P). The log maps [0, 1] to (−∞, +∞), so it
  can be set equal to a linear formula. 0 = "50/50".
- Probability: P = 1 / (1 + e^(−z)), where z = b0 + b1·x1 + b2·x2 (an S-shaped curve).
- exp(b) = the factor by which the odds change when the variable increases by 1.
- b2 = the effect of one more loss in a row **at the same** rating difference.

Tests:
- **Wald:** z = b2_hat / SE(b2_hat) ~ N(0, 1), |z| > 1.96 → reject H0 at 5%. SE = standard error of the estimate.
  One player gives up to 20 matches, which are not independent, so SE is **clustered by player** (it allows the
  matches of one player to be correlated; the usual SE would be too small).
- **LRT:** compare `win ~ rating_diff` with `win ~ rating_diff + loss_streak`,
  LR = 2·(logL_full − logL_short) ~ χ²(1). It assumes independent rows, so it is reported next to the clustered
  Wald test, not instead of it.

The data show that nothing happens until the third loss (win rate by streak). Because this shape was seen in the
data, it is reported as an **illustration** of the planned test, not as a separate test: `loss_streak` as
categories 0, 1, …, 5+ (joint clustered Wald test, χ²(5)) and the indicator `after_streak` (3+ losses).

Also reported: average marginal effects in percentage points; the smallest effect detectable with 80% power; the
model as a classifier, estimated on part of the data and tested on the rest (5-fold cross-validation by player:
log-loss, AUC, accuracy, confusion matrix). Accuracy alone is a poor measure here: when teams are balanced the
outcome is close to a coin flip, so a good model still has accuracy near 55%.

Sensitivity checks: `own_rating` as a control, `full_diff` instead of `rating_diff`, party size, solo players
only, without Herald (floor of the scale) or Immortal (rank capped), without abandoned matches, only rows where
most ranks come from real rank history.

Conclusion: p > 0.05 → no evidence of an effect beyond rating (with the detectable size stated); p < 0.05 and
b2 < 0 → a losing streak lowers the chances. Comment on the size of exp(b2), not only on significance.

## H2: matchmaking is fair

Difference from H1: H2 is about the **composition** of the match (before the game); H1 is about the **outcome**
once the composition is accounted for.

**A. Overall.** H0: mean(`full_diff`) = 0. The matchmaker balances whole teams **including** the player, so
`full_diff` is the right variable; `rating_diff` leaves the player out and is not expected to be 0 for a player
rated above or below their lobby. One-sample t-test (with a clustered SE), checked with Wilcoxon signed-rank:

```
t = mean(D) / (s_D / sqrt(n)) ~ t(n-1)
```

**B. After a losing streak** (`loss_streak ≥ 3`) vs the rest. H0: the mean `rating_diff` is equal; H1: after a
streak the player's team is weaker (one-sided). Welch's two-sample t-test (does not require equal variances),
checked with Mann–Whitney:

```
t = (mean_X - mean_Y) / sqrt(s_X^2/n1 + s_Y^2/n2)
```

Not rejecting H0 does not prove fairness, so we also give the 95% confidence interval of the difference and
convert its worst end into percentage points of win probability (× the effect of one star from H1). This bounds
how large a rating-based "loser queue" could be.

Why t and not z: the variance is unknown, so we plug in the sample s. With a large sample they are almost the same
(CLT).

Robustness check (outliers): Wilcoxon.
- **Signed-rank (for A):** rank |D|, W+ = sum of the ranks of the positive values.
  E = n(n+1)/4, Var = n(n+1)(2n+1)/24, Z = (W+ − E)/sqrt(Var).
- **Mann–Whitney (for B):** U = number of pairs with X_i < Y_j. E = n1·n2/2, Var = n1·n2·(n1+n2+1)/12.

These were not covered in the course, so the report explains how they work.

**Who is matched, teammates or opponents?** `opp_gap − mate_gap = opp_rating − team_rating = −rating_diff`, so
comparing the two gaps is exactly test B. How both gaps move after a streak is described in E3.

The three planned tests (H1, H2-A, H2-B) are corrected for multiple testing with the **Holm** method.

## Exploratory analyses (chosen after looking at the data)

| | Question | Method |
|---|---|---|
| E1 | Is the H1 effect about *who* gets into streaks, or does it hold for the same player? | conditional logit with player fixed effects; long-run win rate as a control |
| E2 | Losses only, or form in both directions? | H1 + 3+ win streak |
| E3 | How does the system match the player after a streak? | `mate_gap`, `opp_gap` ~ `loss_streak` + `own_rating`; `full_diff` after a streak |
| E4 | Are streaks longer than chance? | χ² goodness of fit of the losing streak to the geometric law; runs test; permutation tests (whole history and within blocks of 20 games) |
| E5 | Does the effect fade after a break (tilt) or persist (form)? | H1 split by the pause before the match (< 1 h vs ≥ 1 h), interaction |
| E6 | Are lost games after a streak shorter? | duration ~ `after_streak` × `win` + `rating_diff` |

**E4, χ² goodness of fit.** If a player's results were independent with win probability p, the losing streak before
a game would follow the geometric law P(k) = (1−p)^k · p. Observed and expected counts of k = 0, 1, …, 7, 8+ are
compared with χ² = Σ (O − E)² / E (each player with their own p; df = 8, approximate because the p are estimated
from long histories). Too many long streaks → results are not independent. Permutation tests shuffle each player's
results and count streaks of 5+; shuffling within blocks of 20 consecutive games keeps slow changes of skill, so
what remains is short-range dependence.

## How H1 and H2 answer the question

- H2: does the system "rig" the teams after a streak.
- H1: is there an effect on the outcome beyond team composition/rating.
- E1–E6: what the H1 effect is made of (who gets into streaks, form, tilt).

## Notes on the analysis

- **Sampling artifact at the edges of the scale.** The sample has the same number of players per medal, so extreme
  medals are over-represented. A player selected for an extreme medal is less extreme in true skill (regression to
  the mean), and Herald has a floor, Immortal a cap. Around such players the lobbies are closer to the middle:
  `mate_gap` and `opp_gap` are about +3 stars for Heralds and about −1 for Divines, and `full_diff` is negative at
  Herald–Crusader. H2-A is therefore also checked at Archon–Legend, where neither applies.
- **Our rank lags the hidden MMR.** After a few losses the player's MMR has already dropped, while the medal (and
  our reconstruction of it) changes later. The matchmaker follows the MMR, so after a streak both teammates and
  opponents are lower than the player's medal (E3), and `full_diff` looks slightly positive. Both are consistent
  with fair matching on MMR.
- **Medals are coarse and noisy.** Teams are balanced on MMR, so the measured `rating_diff` is mostly noise around
  a small true difference; a weak effect of rating on the outcome (AUC ≈ 0.55) is a sign of balanced matches, not
  of "other factors".
- **Power.** A significant estimate close to the detectable size is likely an overestimate; sub-analyses (solo
  players, fixed effects, splits) are read by the size and direction of the effect, not only by p.
