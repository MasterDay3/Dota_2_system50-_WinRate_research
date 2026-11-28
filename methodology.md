# Matchmaking and Losing Streaks in Dota 2: Methodology

**Team:** Anastasiia Lem, Maksym Shkunda, Mykola Zabulskyi

## Instructor feedback (and what we do about it)

- "We get stomped" may be explained simply by a low rating → we test whether there is an effect **beyond** rating.
- Does anything matter, or only rating → H1 (logistic regression).
- Hypotheses with clearly defined variables → see the variable list below.
- Plot the distributions first, then formulate hypotheses.
- Blue/red team (Radiant/Dire) is not needed → removed.
- Look at the opponents: who is being matched, the teammates or the opponents → H2, part C.

## Goal

Is the outcome of a ranked match explained only by the rating difference between the teams, or does a losing
streak before the match also matter ("loser queue")? Does the system build fair teams after a losing streak?

## Data

Source: OpenDota API (<https://docs.opendota.com>), ranked matches only (`lobby_type = 7`).
One observation = one match from one player's point of view. How the data are collected: [README.md](README.md).

| Variable | Description |
|---|---|
| `win` | 0/1, match outcome for the player |
| `own_rating` | the player's rating (from `rank_tier`, converted to numbers) |
| `team_rating` | mean rating of the 4 teammates (excluding the player) |
| `opp_rating` | mean rating of the 5 opponents |
| `rating_diff` | `team_rating − opp_rating` |
| `loss_streak` | number of consecutive losses **before** the match |

**Limitation:** true MMR is not public. In OpenDota match details, `rank_tier` is the player's **current** rank,
not their rank at the time of the match. We therefore reconstruct each player's rank at match time from their
rank-change history (details in [README.md](README.md)).

## Plots (descriptive analysis)

1. Histograms of `own_rating` and `rating_diff`: center, spread, skewness, kurtosis, outliers.
2. Scatterplot of `opp_rating` vs `team_rating` with the line y = x.
3. Win rate by `rating_diff` intervals.
4. Boxplots of `rating_diff`: after a streak of 3+ losses vs the rest.

## H1: the outcome is determined by rating only

Logistic regression (= logit model):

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
- b2 = the effect of a losing streak **at the same** rating difference.

Tests:
- **Wald:** z = b2_hat / SE(b2_hat) ~ N(0, 1). SE = standard error of the estimate (how much the estimate would
  vary across other samples). |z| > 1.96 → reject H0 at 5%.
- **LRT:** compare `win ~ rating_diff` with `win ~ rating_diff + loss_streak`.
  LR = 2·(logL_full − logL_short) ~ χ²(1).

Classifier: train 70% / test 30%, predict "win" if P > 0.5, confusion matrix + accuracy. Compare the accuracy of
the models with and without `loss_streak`.

Also show: curves of P(win) against `rating_diff` for `loss_streak` = 0 and = 5. If they nearly coincide → no
effect.

Conclusion: p > 0.05 → rating explains everything; p < 0.05 and b2 < 0 → a losing streak lowers the chances.
Comment separately on the size of exp(b2), not only on significance.

```r
m_short <- glm(win ~ rating_diff, data = df, family = binomial)
m_full  <- glm(win ~ rating_diff + loss_streak, data = df, family = binomial)
summary(m_full); exp(coef(m_full))
anova(m_short, m_full, test = "LRT")
```

## H2: matchmaking is fair

Difference from H1: H2 is about the **composition** of the match (before the game, variable `rating_diff`);
H1 is about the **outcome** once the composition is accounted for (variable `win`).

**A. Overall.** H0: mean(`rating_diff`) = 0. One-sample t-test:

```
t = mean(D) / (s_D / sqrt(n)) ~ t(n-1)
```

**B. After a losing streak** (`loss_streak ≥ 3`) vs the rest. H0: the mean `rating_diff` is equal; H1: after a
streak the opponents are stronger. Welch's two-sample t-test (does not require equal variances):

```
t = (mean_X - mean_Y) / sqrt(s_X^2/n1 + s_Y^2/n2)
```

**C. Who is being matched** — the same test for:
- `mate_gap = team_rating − own_rating` (teammates)
- `opp_gap = opp_rating − own_rating` (opponents)

Why t and not z: the variance is unknown, so we plug in the sample s. With a large sample they are almost the same
(CLT).

Robustness check (outliers): Wilcoxon.
- **Signed-rank (for A):** rank |D|, W+ = sum of the ranks of the positive values.
  E = n(n+1)/4, Var = n(n+1)(2n+1)/24, Z = (W+ − E)/sqrt(Var).
- **Mann–Whitney (for B, C):** U = number of pairs with X_i < Y_j. E = n1·n2/2, Var = n1·n2·(n1+n2+1)/12.

If we use Wilcoxon, the report must explain how it works (it was not covered in the course).

```r
t.test(df$rating_diff, mu = 0)
t.test(rating_diff ~ after_streak, data = df)
wilcox.test(df$rating_diff, mu = 0)
wilcox.test(rating_diff ~ after_streak, data = df)
```

## How H1 and H2 answer the question

- H2: does the system "rig" the teams.
- H1: is there an effect on the outcome beyond team composition/rating.
- Neither is rejected → "the game stomps us" is not supported; rating explains everything.

## Notes on the analysis

- **H2-A: under fair matching the expected value is not necessarily 0.** `team_rating` excludes the player, while
  the system balances the teams including them. A player rated above the lobby average gets weaker teammates, so
  `rating_diff < 0` even when matchmaking is fair. To test fairness, use the full team instead:
  `full_diff = (n_team_rated · team_rating + own_rating) / (n_team_rated + 1) − opp_rating`
  (all columns are in the dataset), and keep `rating_diff` as a descriptive variable.
- **H2-C: `mate_gap` and `opp_gap` depend on `own_rating` by construction.** After a losing streak `own_rating`
  is lower, so compare the groups while controlling for the player's rating (e.g. the regression
  `gap ~ loss_streak + own_rating`, or comparisons within rank groups).
- A rank medal is a coarser scale than the hidden MMR the system balances on, so even fair matching produces
  some spread in `rating_diff`.
