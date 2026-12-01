"""Descriptive plots and hypothesis tests (H1, H2) for data/dota_matches.csv.

Run: python3 analysis.py            (reads data/dota_matches.csv, or all data/shards/*.csv if it is missing)
     DATA=path/to/file.csv python3 analysis.py
Writes figures to figures/ and prints every test. Methodology: methodology.md.
"""

import os

# Plotting and model fitting are the task itself: matplotlib draws the figures, scipy gives the test
# distributions (t, Wilcoxon, Mann-Whitney), statsmodels fits the logit / OLS with standard errors.
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import statsmodels.api as sm
from scipy import stats

import collect_matches as cm

HERE = os.path.dirname(os.path.abspath(__file__))
FIG_DIR = os.path.join(HERE, "figures")
STREAK = 3                      # "after a losing streak" = loss_streak >= 3
TRAIN_SHARE = 0.7


# ---------------------------------------------------------------- data

def load_rows():
    path = os.environ.get("DATA") or cm.OUTPUT
    if os.path.exists(path):
        return cm.read_csv(path), os.path.relpath(path, HERE)
    files = sorted(f for f in os.listdir(cm.SHARD_DIR) if f.endswith(".csv"))
    rows = []
    for f in files:
        rows += cm.read_csv(os.path.join(cm.SHARD_DIR, f))
    return cm.dedupe_rows(rows), "shards: " + ", ".join(files)


def derive(row):
    """Adds full_diff, mate_gap, opp_gap and after_streak to one dataset row."""
    n, team, own, opp = row["n_team_rated"], row["team_rating"], row["own_rating"], row["opp_rating"]
    out = dict(row)
    out["full_diff"] = None if own is None else (n * team + own) / (n + 1) - opp
    out["mate_gap"] = None if own is None else team - own
    out["opp_gap"] = None if own is None else opp - own
    out["after_streak"] = int(row["loss_streak"] >= STREAK)
    return out


def column(rows, key):
    return np.array([r[key] for r in rows], dtype=float)


def in_train(row):
    """Deterministic 70/30 split by match and player, so reruns give the same split."""
    return cm.pseudo_random_key(row["match_id"], row["account_id"]) % 1000 < TRAIN_SHARE * 1000


def win_rate_bins(diffs, wins, edges):
    """[(low, high, n, win rate, 95% half-width)] for diffs in [low, high); empty bins are skipped."""
    out = []
    for lo, hi in zip(edges[:-1], edges[1:]):
        sel = [w for d, w in zip(diffs, wins) if lo <= d < hi]
        if sel:
            p = sum(sel) / len(sel)
            out.append((lo, hi, len(sel), p, 1.96 * (p * (1 - p) / len(sel)) ** 0.5))
    return out


# ---------------------------------------------------------------- printing helpers

def section(title):
    print(f"\n==== {title} ====")


def shape(name, x):
    x = x[~np.isnan(x)]
    print(f"{name:12s} n={len(x):5d} mean={x.mean():7.3f} sd={x.std(ddof=1):6.3f} "
          f"median={np.median(x):6.2f} min={x.min():6.2f} max={x.max():6.2f} "
          f"skew={stats.skew(x):6.3f} excess kurtosis={stats.kurtosis(x):6.3f}")


def p_fmt(p):
    return f"{p:.4f}" if p >= 1e-4 else f"{p:.1e}"


# ---------------------------------------------------------------- plots

def save(fig, name):
    fig.tight_layout()
    fig.savefig(os.path.join(FIG_DIR, name), dpi=150)
    plt.close(fig)
    print(f"  saved figures/{name}")


def plot_distributions(rows):
    fig, ax = plt.subplots(2, 2, figsize=(10, 7))
    for a, key, bins in ((ax[0, 0], "own_rating", np.arange(0.5, 37.5, 1)),
                         (ax[0, 1], "loss_streak", np.arange(-0.5, 15.5, 1)),
                         (ax[1, 0], "rating_diff", 30),
                         (ax[1, 1], "full_diff", 30)):
        x = column(rows, key)
        a.hist(x[~np.isnan(x)], bins=bins, color="#4C72B0", edgecolor="white")
        a.set_title(key)
        a.set_ylabel("rows")
        if key.endswith("diff"):
            a.axvline(0, color="black", lw=1)
    save(fig, "1_distributions.png")


def plot_team_vs_opp(rows):
    team, opp = column(rows, "team_rating"), column(rows, "opp_rating")
    fig, ax = plt.subplots(figsize=(6, 6))
    ax.scatter(team, opp, s=10, alpha=0.4, color="#4C72B0")
    lim = [0, 37]
    ax.plot(lim, lim, color="black", lw=1, label="y = x")
    ax.set_xlim(lim)
    ax.set_ylim(lim)
    ax.set_xlabel("team_rating (4 teammates)")
    ax.set_ylabel("opp_rating (5 opponents)")
    ax.legend()
    save(fig, "2_team_vs_opp.png")


def plot_win_rate(rows):
    edges = [-np.inf, -2, -1, -0.5, 0, 0.5, 1, 2, np.inf]
    b = win_rate_bins(column(rows, "rating_diff"), column(rows, "win"), edges)
    labels = [f"[{lo:g}, {hi:g})" for lo, hi, *_ in b]
    fig, ax = plt.subplots(figsize=(9, 4.5))
    ax.errorbar(range(len(b)), [x[3] for x in b], yerr=[x[4] for x in b], fmt="o", capsize=4)
    ax.axhline(0.5, color="black", lw=1)
    ax.set_xticks(range(len(b)), [f"{l}\nn={x[2]}" for l, x in zip(labels, b)], fontsize=8)
    ax.set_xlabel("rating_diff interval")
    ax.set_ylabel("win rate (95% CI)")
    save(fig, "3_win_rate_by_rating_diff.png")
    for l, x in zip(labels, b):
        print(f"  rating_diff {l:14s} n={x[2]:4d} win rate={x[3]:.3f} +- {x[4]:.3f}")


def plot_boxplots(rows):
    fig, ax = plt.subplots(1, 4, figsize=(13, 4.5))
    for a, key in zip(ax, ("rating_diff", "full_diff", "mate_gap", "opp_gap")):
        groups = [[r[key] for r in rows if r["after_streak"] == g and r[key] is not None] for g in (0, 1)]
        a.boxplot(groups)
        a.set_xticks([1, 2], [f"rest\nn={len(groups[0])}", f"streak {STREAK}+\nn={len(groups[1])}"])
        a.axhline(0, color="black", lw=1)
        a.set_title(key)
    save(fig, "4_boxplots_by_streak.png")


def plot_logit_curves(model, rows):
    x = np.linspace(-4, 4, 200)
    fig, ax = plt.subplots(figsize=(7, 4.5))
    for s in (0, 5):
        z = model.params[0] + model.params[1] * x + model.params[2] * s
        ax.plot(x, 1 / (1 + np.exp(-z)), label=f"loss_streak = {s}")
    ax.axhline(0.5, color="black", lw=1)
    ax.set_xlabel("rating_diff")
    ax.set_ylabel("P(win)")
    ax.legend()
    save(fig, "5_logit_curves.png")


# ---------------------------------------------------------------- H1

def fit_logit(rows, names):
    X = sm.add_constant(np.column_stack([column(rows, n) for n in names]), has_constant="add")
    return sm.Logit(column(rows, "win"), X).fit(disp=0)


def accuracy(model, rows, names):
    X = sm.add_constant(np.column_stack([column(rows, n) for n in names]), has_constant="add")
    pred = (model.predict(X) > 0.5).astype(float)
    y = column(rows, "win")
    tp, tn = int(((pred == 1) & (y == 1)).sum()), int(((pred == 0) & (y == 0)).sum())
    fp, fn = int(((pred == 1) & (y == 0)).sum()), int(((pred == 0) & (y == 1)).sum())
    return (tp + tn) / len(y), (tp, fp, fn, tn)


def h1(rows):
    section("H1: is the outcome explained by rating only? (logit)")
    short, full = fit_logit(rows, ["rating_diff"]), fit_logit(rows, ["rating_diff", "loss_streak"])
    b, se = full.params, full.bse
    print(f"win ~ rating_diff + loss_streak, n={int(full.nobs)}")
    for i, name in enumerate(("const", "rating_diff", "loss_streak")):
        print(f"  {name:12s} b={b[i]:8.4f} SE={se[i]:.4f} z={b[i] / se[i]:7.3f} "
              f"p={p_fmt(full.pvalues[i])} exp(b)={np.exp(b[i]):.3f}")
    lr = 2 * (full.llf - short.llf)
    print(f"  Wald (b2 = 0): z={b[2] / se[2]:.3f}, p={p_fmt(full.pvalues[2])}")
    print(f"  LRT  short vs full: LR={lr:.3f}, df=1, p={p_fmt(stats.chi2.sf(lr, 1))}")

    groups = column(rows, "account_id")
    X = sm.add_constant(np.column_stack([column(rows, n) for n in ("rating_diff", "loss_streak")]))
    cl = sm.Logit(column(rows, "win"), X).fit(disp=0, cov_type="cluster", cov_kwds={"groups": groups})
    print(f"  robustness, SE clustered by player ({len(set(groups))} players): "
          f"b2={cl.params[2]:.4f} SE={cl.bse[2]:.4f} p={p_fmt(cl.pvalues[2])}")
    ctrl = fit_logit(rows, ["rating_diff", "loss_streak", "own_rating"])
    print(f"  robustness, + own_rating: b2={ctrl.params[2]:.4f} SE={ctrl.bse[2]:.4f} "
          f"p={p_fmt(ctrl.pvalues[2])}")

    train = [r for r in rows if in_train(r)]
    test = [r for r in rows if not in_train(r)]
    print(f"  classifier: train {len(train)} / test {len(test)} rows, predict win if P > 0.5")
    for names in (["rating_diff"], ["rating_diff", "loss_streak"]):
        acc, (tp, fp, fn, tn) = accuracy(fit_logit(train, names), test, names)
        print(f"    {' + '.join(names):26s} test accuracy={acc:.3f}  "
              f"confusion [pred win: TP={tp} FP={fp}] [pred loss: FN={fn} TN={tn}]")
    return full


# ---------------------------------------------------------------- H2

def t_one(name, x):
    x = x[~np.isnan(x)]
    t = stats.ttest_1samp(x, 0)
    w = stats.wilcoxon(x[x != 0])
    print(f"  {name:12s} mean={x.mean():7.3f} n={len(x)}  t={t.statistic:7.3f} p={p_fmt(t.pvalue)}  "
          f"Wilcoxon signed-rank p={p_fmt(w.pvalue)}")


def t_two(name, rows):
    a = np.array([r[name] for r in rows if r["after_streak"] == 1 and r[name] is not None], dtype=float)
    b = np.array([r[name] for r in rows if r["after_streak"] == 0 and r[name] is not None], dtype=float)
    t = stats.ttest_ind(a, b, equal_var=False)
    u = stats.mannwhitneyu(a, b)
    print(f"  {name:12s} streak {STREAK}+: mean={a.mean():7.3f} (n={len(a)})  rest: mean={b.mean():7.3f} "
          f"(n={len(b)})  Welch t={t.statistic:7.3f} p={p_fmt(t.pvalue)}  Mann-Whitney p={p_fmt(u.pvalue)}")


def ols_gap(name, rows):
    rows = [r for r in rows if r[name] is not None]
    X = sm.add_constant(np.column_stack([column(rows, "loss_streak"), column(rows, "own_rating")]))
    m = sm.OLS(column(rows, name), X).fit(cov_type="cluster",
                                          cov_kwds={"groups": column(rows, "account_id")})
    print(f"  {name} ~ loss_streak + own_rating (SE clustered by player): "
          f"b_streak={m.params[1]:.4f} SE={m.bse[1]:.4f} p={p_fmt(m.pvalues[1])}; "
          f"b_own={m.params[2]:.4f}")


def h2(rows):
    section("H2-A: overall, is the match balanced? (H0: mean = 0)")
    t_one("full_diff", column(rows, "full_diff"))
    t_one("rating_diff", column(rows, "rating_diff"))
    print("  (full_diff includes the player; rating_diff is expected below 0 for players above their lobby)")

    section(f"H2-B: after a losing streak ({STREAK}+) vs the rest")
    for name in ("rating_diff", "full_diff"):
        t_two(name, rows)

    section("H2-C: who is matched to the player, teammates or opponents?")
    for name in ("mate_gap", "opp_gap"):
        t_two(name, rows)
    for name in ("mate_gap", "opp_gap", "full_diff"):
        ols_gap(name, rows)


# ---------------------------------------------------------------- main

def main():
    raw, source = load_rows()
    rows = [derive(r) for r in raw if r["own_rating"] is not None]
    os.makedirs(FIG_DIR, exist_ok=True)
    section("data")
    print(f"source: {source}")
    print(f"rows: {len(rows)} (dropped {len(raw) - len(rows)} without own_rating), "
          f"players: {len({r['account_id'] for r in rows})}, matches: {len({r['match_id'] for r in rows})}, "
          f"win rate: {column(rows, 'win').mean():.3f}, after streak {STREAK}+: "
          f"{sum(r['after_streak'] for r in rows)}")
    for key in ("own_rating", "loss_streak", "rating_diff", "full_diff", "team_rating", "opp_rating"):
        shape(key, column(rows, key))

    section("plots")
    plot_distributions(rows)
    plot_team_vs_opp(rows)
    plot_win_rate(rows)
    plot_boxplots(rows)
    model = h1(rows)
    section("plots (model)")
    plot_logit_curves(model, rows)
    h2(rows)


if __name__ == "__main__":
    main()
