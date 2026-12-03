"""Extra figures: is a match decided only by the rating difference, or also by streaks?

Run: python3 extra_figures.py        (needs matplotlib, numpy, pandas, statsmodels)
Reads data/dota_matches.csv (or data/shards/*.csv before the merge) and, for figures 3 and 4, the ranked results
of every focal player since 2024 from data/focal_results.csv (written by history_features.py).
Writes PNGs to figures/extra/; explanations are in figures/extra/README.md.
"""

import glob
import os

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.ticker as mt
import numpy as np
import pandas as pd
import statsmodels.formula.api as smf

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "figures", "extra")
N_SHUFFLES = 200

BLUE, ORANGE, LIGHT_BLUE = "#2a78d6", "#eb6834", "#86b6ef"
INK, INK2, GRID, SURF = "#0b0b0b", "#52514e", "#e4e3df", "#fcfcfb"
plt.rcParams.update({
    "font.size": 11, "axes.edgecolor": INK2, "axes.labelcolor": INK2, "xtick.color": INK2, "ytick.color": INK2,
    "axes.spines.top": False, "axes.spines.right": False, "figure.facecolor": SURF, "axes.facecolor": SURF,
    "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.8, "axes.axisbelow": True,
    "savefig.dpi": 160, "savefig.bbox": "tight"})
PCT = mt.PercentFormatter(1, decimals=0)


# ---------------------------------------------------------------- helpers

def ci95(p, n):
    return 1.96 * np.sqrt(p * (1 - p) / n)


def dots(ax, x, y, err, color):
    ax.errorbar(x, y, yerr=err, fmt="o", color=color, ms=8, lw=2, capsize=0, mec=SURF, mew=2, zorder=3)


def finish(fig, ax, name, title, subtitle, note, note_y=-0.2):
    """Title, one-line subtitle with the takeaway, and a 'how to read' note under the plot."""
    ax.set_title(title, loc="left", fontsize=14, color=INK, pad=24, fontweight="bold")
    ax.text(0, 1.02, subtitle, transform=ax.transAxes, color=INK2, fontsize=10)
    ax.text(0, note_y, note, transform=ax.transAxes, color=INK2, fontsize=9, va="top", linespacing=1.4)
    fig.savefig(os.path.join(OUT, name))
    plt.close(fig)
    print("wrote figures/extra/" + name)


def cluster_fit(formula, df, kind=smf.logit):
    model = kind(formula, df)
    kw = {"disp": 0} if kind is smf.logit else {}
    return model.fit(cov_type="cluster", cov_kwds={"groups": pd.factorize(df.account_id)[0]}, **kw)


def load_rated():
    merged = os.path.join(HERE, "data", "dota_matches.csv")
    if os.path.exists(merged):
        df = pd.read_csv(merged)
    else:
        files = [f for f in glob.glob(os.path.join(HERE, "data", "shards", "*.csv")) if os.path.getsize(f) > 200]
        df = pd.concat(pd.read_csv(f) for f in files)
    return df.drop_duplicates(["match_id", "account_id"]).dropna(subset=["rating_diff"]).reset_index(drop=True)


def load_histories():
    """Results (1 = win) of every focal player with >= 50 ranked games since 2024, oldest first."""
    path = os.path.join(HERE, "data", "focal_results.csv")
    if not os.path.exists(path):
        return []
    res = pd.read_csv(path, dtype={"results": str})
    return [np.frombuffer(r.encode(), dtype=np.uint8) - 48 for r in res.results if len(r) >= 50]


def signed_streaks(w):
    """Streak before each match: +k after k wins in a row, -k after k losses, 0 for the first match."""
    out, cur = [], 0
    for x in w:
        out.append(cur)
        cur = (cur + 1 if cur >= 0 else 1) if x else (cur - 1 if cur <= 0 else -1)
    return out


def count_runs(w, value, k=5):
    """Number of runs of k or more equal results `value` in a row."""
    hit = np.concatenate([[0], (w == value).astype(np.int8), [0]])
    starts, ends = np.flatnonzero(np.diff(hit) == 1), np.flatnonzero(np.diff(hit) == -1)
    return int(((ends - starts) >= k).sum())


def shuffle_within(w, block, rng):
    """Shuffles the results inside consecutive blocks of `block` games (the whole history if block = 0)."""
    if not block:
        return rng.permutation(w)
    return np.concatenate([rng.permutation(w[i:i + block]) for i in range(0, len(w), block)])


# ---------------------------------------------------------------- figures from rated matches

def fig_rating_diff(R):
    edges = [-99, -2, -1, -0.25, 0.25, 1, 2, 99]
    labels = ["≤ −2", "−2…−1", "−1…0", "≈ 0", "0…+1", "+1…+2", "≥ +2"]
    g = R.groupby(pd.cut(R.rating_diff, edges, labels=labels), observed=True).win.agg(["mean", "size"])
    fig, ax = plt.subplots(figsize=(8, 4.5))
    ax.axhline(0.5, color=INK2, lw=1, ls="--")
    x = np.arange(len(g))
    dots(ax, x, g["mean"], ci95(g["mean"], g["size"]), BLUE)
    for i, (m, n) in enumerate(zip(g["mean"], g["size"])):
        ax.text(i + 0.1, m, f"{m:.0%}", va="center", color=INK, fontsize=10)
    ax.set_xticks(x, labels)
    ax.set_xlabel("Rating difference of the teams in medal stars (my team − opponents)")
    ax.set_ylabel("Win rate"); ax.set_ylim(0.3, 0.75); ax.yaxis.set_major_formatter(PCT)
    finish(fig, ax, "1_rating_diff.png", "1. Teams are balanced, so rating differences decide little",
           f"Even a team 2+ stars stronger wins only ~{g['mean'].iloc[-1]:.0%}. {len(R)} matches",
           "How to read: each dot is the win rate in matches with this rating difference, the bar is the 95% confidence\n"
           "interval, the dashed line is 50%. The slope is real but small: the matchmaker balances teams on hidden MMR,\n"
           "so the medal differences we see are small and partly measurement noise.", -0.22)


def fig_loss_streak(R):
    g = R.groupby(R.loss_streak.clip(upper=5).astype(int)).win.agg(["mean", "size"])
    fig, ax = plt.subplots(figsize=(8, 4.5))
    ax.axhline(R.win.mean(), color=INK2, lw=1, ls="--")
    ax.text(2.5, R.win.mean() + 0.005, "all matches", color=INK2, fontsize=9, ha="center")
    for i, (s, m, n) in enumerate(zip(g.index, g["mean"], g["size"])):
        dots(ax, [i], [m], [ci95(m, n)], BLUE if s < 3 else ORANGE)
        ax.text(i, m + ci95(m, n) + 0.012, f"{m:.0%}\nn={n}", ha="center", color=INK, fontsize=9)
    ax.set_xticks(range(len(g)), ["0", "1", "2", "3", "4", "5+"])
    ax.set_xlabel("Losses in a row before the match")
    ax.set_ylabel("Win rate"); ax.set_ylim(0.3, 0.68); ax.yaxis.set_major_formatter(PCT)
    finish(fig, ax, "2_loss_streak.png", "2. The win rate drops from the third loss in a row",
           "After 0–2 losses nothing changes; after 3 or more the win rate is lower",
           "How to read: a dot is the win rate in matches played after this many losses in a row; the bar is the 95% CI,\n"
           "n is the number of matches. Orange dots (3+) are \"after a streak\" in the report. Groups 4 and 5+ are small,\n"
           "so their intervals are wide. The shape was seen in the data, so the planned test uses the streak length itself.",
           -0.2)


def fig_duration(R):
    R = R.assign(after3=(R.loss_streak >= 3).astype(int), dur=R.duration / 60)
    res = cluster_fit("dur ~ after3 * win + rating_diff", R, smf.ols)
    p = res.pvalues["after3"]
    g = R.groupby(["after3", "win"]).dur.agg(["mean", "sem"])
    fig, ax = plt.subplots(figsize=(7.5, 4.5))
    width = 0.36
    for j, (a, color, label) in enumerate([(0, BLUE, "other matches"), (1, ORANGE, "after 3+ losses")]):
        vals = [g.loc[(a, 0), "mean"], g.loc[(a, 1), "mean"]]
        errs = [1.96 * g.loc[(a, 0), "sem"], 1.96 * g.loc[(a, 1), "sem"]]
        xs = np.arange(2) + (j - 0.5) * (width + 0.02)
        ax.bar(xs, vals, width, color=color, label=label, yerr=errs, error_kw=dict(ecolor=INK2, lw=1.5))
        for xx, v, e in zip(xs, vals, errs):
            ax.text(xx, v + e + 0.6, f"{v:.1f} min", ha="center", fontsize=10, color=INK)
    ax.set_xticks([0, 1], ["Lost matches", "Won matches"])
    ax.set_ylabel("Mean duration, min"); ax.set_ylim(0, 50)
    ax.legend(frameon=False, loc="lower center", ncol=2, bbox_to_anchor=(0.5, -0.24))
    lost_gap = g.loc[(0, 0), "mean"] - g.loc[(1, 0), "mean"]
    finish(fig, ax, "5_duration.png", "5. Lost matches after a streak end sooner",
           f"Lost matches after a 3+ streak are ~{lost_gap:.0f} min shorter (p = {p:.3f}, exploratory)",
           "How to read: bar height is the mean match duration, the thin line on top is the 95% CI. After a losing streak, lost\n"
           "matches end sooner (the team collapses or gives up earlier); won matches do not change. Abandons do not explain\n"
           "it. p is from a regression with rating_diff controlled and SE clustered by player; one of several exploratory tests.",
           -0.33)


def fig_rating_by_tier(R):
    tier = pd.cut((R.own_rating - 1) // 5 + 1, [0, 3, 6, 8],
                  labels=["Herald–Crusader", "Archon–Legend", "Divine–Immortal"])
    rows = []
    for name, d in R.groupby(tier, observed=True):
        r = cluster_fit("win ~ rating_diff", d)
        lo, hi = r.conf_int().loc["rating_diff"]
        rows.append((name, r.params.rating_diff, lo, hi, len(d)))
    fig, ax = plt.subplots(figsize=(8.5, 4))
    ax.axvline(0, color=INK2, lw=1)
    for i, (name, b, lo, hi, n) in enumerate(rows):
        ax.errorbar([b], [i], xerr=[[b - lo], [hi - b]], fmt="o", color=BLUE, ms=8, lw=2, mec=SURF, mew=2)
        ax.text(hi + 0.02, i, f"n={n}", va="center", color=INK2, fontsize=9)
    ax.set_yticks(range(len(rows)), [r[0] for r in rows]); ax.invert_yaxis(); ax.grid(axis="y", visible=False)
    ax.set_xlabel("Effect of +1 star of rating difference (logit coefficient)")
    finish(fig, ax, "6_rating_by_tier.png", "6. At the top, rating says little",
           "At low and middle ranks rating predicts the outcome, at Divine–Immortal it hardly does",
           "How to read: a dot is how much +1 star of rating difference raises the log-odds of winning, the line is the\n"
           "95% CI; a line crossing 0 means no visible effect. All Immortals share one value (36), so rating cannot tell\n"
           "their teams apart. This limits the rating control for these ranks.", -0.22)


# ---------------------------------------------------------------- figures from full histories

def fig_momentum(H):
    dev = {k: [] for k in range(-5, 6) if k}
    for w in H:
        st = signed_streaks(w)
        for i in range(len(w)):
            if st[i] == 0:
                continue
            # local level: games i-60..i+60 without i-10..i+10, so neither the streak nor skill drift counts
            idx = [j for j in range(max(0, i - 60), min(len(w), i + 61)) if abs(j - i) > 10]
            if len(idx) >= 40:
                dev[max(-5, min(5, st[i]))].append(w[i] - w[idx].mean())
    ks = list(dev)
    m = [np.mean(dev[k]) for k in ks]
    e = [1.96 * np.std(dev[k]) / np.sqrt(len(dev[k])) for k in ks]
    n = sum(len(v) for v in dev.values())
    fig, ax = plt.subplots(figsize=(8.5, 4.5))
    ax.axhline(0, color=INK2, lw=1)
    for k, mm, ee in zip(ks, m, e):
        dots(ax, [k], [mm], [ee], ORANGE if k < 0 else BLUE)
    ax.set_ylim(-0.11, 0.075)
    ax.yaxis.set_major_locator(mt.MultipleLocator(0.02))
    ax.yaxis.set_major_formatter(mt.FuncFormatter(lambda v, _: f"{v * 100:+.0f}" if round(v * 100) else "0"))
    ax.set_xticks(ks, ["5+ L", "4", "3", "2", "1 L", "1 W", "2", "3", "4", "5+ W"])
    ax.set_xlabel("Streak before the match:  ← losses | wins →")
    ax.set_ylabel("Difference from own level, pp")
    ax.text(-4.75, m[0], f"{m[0] * 100:+.1f} pp", va="center", color=INK, fontsize=10)
    ax.text(5, m[-1] + e[-1] + 0.004, f"{m[-1] * 100:+.1f} pp", ha="center", va="bottom", color=INK, fontsize=10)
    finish(fig, ax, "3_momentum.png", "3. Form: results cluster in both directions",
           f"After losses a player wins less often than their own level, after wins more often. "
           f"{n:,} games, {len(H)} players",
           "How to read: a dot is how much the win rate after such a streak differs from the usual level of the same player\n"
           "(their games within ±60 matches, without the 10 nearest). The bar is the 95% CI. If games were independent, all\n"
           "dots would be at zero; if the rating \"pulled back to 50%\", dots after wins would be below zero.", -0.2)


def fig_streaks_vs_chance(H):
    rng = np.random.default_rng(0)
    rows = []
    for block, label in [(0, "shuffled over the whole history"), (20, "shuffled within blocks of 20 games")]:
        sims = [[shuffle_within(w, block, rng) for w in H] for _ in range(N_SHUFFLES)]
        for value, name in [(0, "5+ losses in a row"), (1, "5+ wins in a row")]:
            observed = sum(count_runs(w, value) for w in H)
            shuffled = np.array([sum(count_runs(w, value) for w in sim) for sim in sims])
            p = (np.sum(shuffled >= observed) + 1) / (N_SHUFFLES + 1)
            rows.append((label, name, observed, shuffled.mean(), p))
    fig, ax = plt.subplots(figsize=(8, 4.5))
    for i, (label, color) in enumerate([("shuffled over the whole history", LIGHT_BLUE),
                                        ("shuffled within blocks of 20 games", BLUE)]):
        sel = [r for r in rows if r[0] == label]
        xs = np.arange(2) + (i - 0.5) * 0.38
        vals = [(o / m - 1) for _, _, o, m, _ in sel]
        ax.bar(xs, vals, 0.36, color=color, label=label)
        for x, v, (_, _, o, m, p) in zip(xs, vals, sel):
            ax.text(x, v + 0.003, f"+{v:.0%}\n{o} vs {m:.0f}", ha="center", va="bottom", fontsize=9, color=INK)
    ax.set_xticks([0, 1], ["5+ losses in a row", "5+ wins in a row"])
    ax.set_ylabel("More streaks than chance"); ax.yaxis.set_major_formatter(PCT)
    ax.set_ylim(0, max((o / m - 1) for _, _, o, m, _ in rows) * 1.45)
    ax.legend(frameon=False, loc="upper left")
    p_max = max(r[4] for r in rows)
    finish(fig, ax, "4_streaks_vs_chance.png", "4. Long streaks of both kinds are more frequent than chance",
           f"{sum(len(w) for w in H):,} games of {len(H)} players since 2024; every excess has p ≤ {p_max:.3f} "
           f"({N_SHUFFLES} shuffles)",
           f"How to read: we shuffled each player's results {N_SHUFFLES} times (same wins and losses, random order) and\n"
           "counted streaks of 5+; a bar is how many more streaks the real order has. Light bars shuffle the whole history,\n"
           "dark bars only within blocks of 20 consecutive games, which keeps slow changes of skill. Win streaks are\n"
           "over-represented as much as losing streaks: results cluster in both directions (form), not only after losses.",
           -0.2)


def main():
    os.makedirs(OUT, exist_ok=True)
    R = load_rated()
    print(f"rated matches: {len(R)}, players: {R.account_id.nunique()}")
    fig_rating_diff(R)
    fig_loss_streak(R)
    fig_duration(R)
    fig_rating_by_tier(R)
    H = load_histories()
    if not H:
        print("no data/focal_results.csv (run history_features.py): figures 3 and 4 skipped")
        return
    print(f"focal histories: {len(H)} players")
    fig_momentum(H)
    fig_streaks_vs_chance(H)


if __name__ == "__main__":
    main()
