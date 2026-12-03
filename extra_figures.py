"""Extra figures: is a match decided only by the rating difference, or also by streaks?

Run: python3 extra_figures.py        (needs matplotlib, numpy, pandas, statsmodels)
Reads data/shards/*.csv (rated matches of all team members) and, for figures 3 and 4, the full ranked
match histories cached in data/raw_cache/players/*/matches.json (only the players collected on this
machine). Writes PNGs to figures/extra/; explanations are in figures/extra/README.md.
"""

import glob
import json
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
HISTORY_FROM = pd.Timestamp("2024-01-01").timestamp()   # recent matchmaking only
N_SHUFFLES = 300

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
    files = [f for f in glob.glob(os.path.join(HERE, "data", "shards", "*.csv")) if os.path.getsize(f) > 200]
    df = pd.concat(pd.read_csv(f) for f in files)
    return df.drop_duplicates(["match_id", "account_id"]).dropna(subset=["rating_diff"]).reset_index(drop=True)


def load_histories():
    """[(wins array, start times array)] per cached player with >= 50 ranked matches, oldest first."""
    out = []
    for f in glob.glob(os.path.join(HERE, "data", "raw_cache", "players", "*", "matches.json")):
        with open(f, encoding="utf-8") as fh:
            ms = sorted((m for m in json.load(fh) if m.get("radiant_win") is not None), key=lambda m: m["start_time"])
        if len(ms) >= 50:
            out.append((np.array([int((m["player_slot"] < 128) == m["radiant_win"]) for m in ms]),
                        np.array([m["start_time"] for m in ms])))
    return out


def signed_streaks(w):
    """Streak before each match: +k after k wins in a row, -k after k losses, 0 for the first match."""
    out, cur = [], 0
    for x in w:
        out.append(cur)
        cur = (cur + 1 if cur >= 0 else 1) if x else (cur - 1 if cur <= 0 else -1)
    return out


def count_loss_runs(w, k=5):
    run = n = 0
    for x in w:
        run = run + 1 if x == 0 else 0
        n += run == k
    return n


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
    ax.set_xlabel("Різниця рейтингів команд у зірках медалі (моя команда − суперники)")
    ax.set_ylabel("Частка перемог"); ax.set_ylim(0.3, 0.75); ax.yaxis.set_major_formatter(PCT)
    finish(fig, ax, "1_rating_diff.png", "1. Рейтинг передбачає результат слабко",
           f"Навіть команда, сильніша на 2+ зірки, виграє лише ~{g['mean'].iloc[-1]:.0%}. {len(R)} матчів",
           "Як читати: кожна точка — частка перемог у матчах з такою різницею рейтингів, вертикальна риска — 95% довірчий\n"
           "інтервал. Пунктир — 50%. Що більший нахил, то сильніше рейтинг визначає результат. Нахил є, але малий:\n"
           "матчмейкінг збирає майже рівні команди, тому результат близький до підкидання монетки.", -0.22)


def fig_loss_streak(R):
    g = R.groupby(R.loss_streak.clip(upper=5).astype(int)).win.agg(["mean", "size"])
    fig, ax = plt.subplots(figsize=(8, 4.5))
    ax.axhline(R.win.mean(), color=INK2, lw=1, ls="--")
    ax.text(2.5, R.win.mean() + 0.005, "усі матчі", color=INK2, fontsize=9, ha="center")
    for i, (s, m, n) in enumerate(zip(g.index, g["mean"], g["size"])):
        dots(ax, [i], [m], [ci95(m, n)], BLUE if s < 3 else ORANGE)
        ax.text(i, m + ci95(m, n) + 0.012, f"{m:.0%}\nn={n}", ha="center", color=INK, fontsize=9)
    ax.set_xticks(range(len(g)), ["0", "1", "2", "3", "4", "5+"])
    ax.set_xlabel("Поразок поспіль перед матчем")
    ax.set_ylabel("Частка перемог"); ax.set_ylim(0.3, 0.68); ax.yaxis.set_major_formatter(PCT)
    finish(fig, ax, "2_loss_streak.png", "2. Поріг після 3 поразок",
           "Після 0–2 поразок нічого не змінюється, з 3-ї поразки поспіль частка перемог падає",
           "Як читати: точка — частка перемог у матчах, перед якими гравець програв стільки разів поспіль; риска — 95% ДІ,\n"
           "n — кількість матчів. Помаранчеві точки (3+) — «після серії» в нашій гіпотезі H1. Інтервали в групах 4 і 5+\n"
           "широкі, бо таких матчів мало, тому в моделі їх об'єднано в одну групу «3+».", -0.2)


def fig_duration(R):
    R = R.assign(after3=(R.loss_streak >= 3).astype(int), dur=R.duration / 60)
    res = cluster_fit("dur ~ after3 * win + rating_diff", R, smf.ols)
    p = res.pvalues["after3"]
    g = R.groupby(["after3", "win"]).dur.agg(["mean", "sem"])
    fig, ax = plt.subplots(figsize=(7.5, 4.5))
    width = 0.36
    for j, (a, color, label) in enumerate([(0, BLUE, "звичайний матч"), (1, ORANGE, "після 3+ поразок")]):
        vals = [g.loc[(a, 0), "mean"], g.loc[(a, 1), "mean"]]
        errs = [1.96 * g.loc[(a, 0), "sem"], 1.96 * g.loc[(a, 1), "sem"]]
        xs = np.arange(2) + (j - 0.5) * (width + 0.02)
        ax.bar(xs, vals, width, color=color, label=label, yerr=errs, error_kw=dict(ecolor=INK2, lw=1.5))
        for xx, v, e in zip(xs, vals, errs):
            ax.text(xx, v + e + 0.6, f"{v:.1f} хв", ha="center", fontsize=10, color=INK)
    ax.set_xticks([0, 1], ["Програні матчі", "Виграні матчі"])
    ax.set_ylabel("Середня тривалість, хв"); ax.set_ylim(0, 50)
    ax.legend(frameon=False, loc="lower center", ncol=2, bbox_to_anchor=(0.5, -0.24))
    lost_gap = g.loc[(0, 0), "mean"] - g.loc[(1, 0), "mean"]
    finish(fig, ax, "5_duration.png", "5. Після серії поразки стають розгромами",
           f"Програні матчі після серії коротші на ~{lost_gap:.0f} хв (p = {p:.3f})",
           "Як читати: висота стовпчика — середня тривалість матчу, риска — 95% ДІ. Після серії поразок програні матчі\n"
           "закінчуються помітно швидше: команда розвалюється або здається раніше. Виграні матчі такими не стають.\n"
           "Це поведінковий слід тільту, який не залежить від рейтингу. p — з регресії з контролем rating_diff.", -0.33)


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
    ax.set_xlabel("Вплив +1 зірки різниці рейтингу (коефіцієнт логіту)")
    finish(fig, ax, "6_rating_by_tier.png", "6. На вершині рейтинг не працює",
           "На низьких і середніх рангах рейтинг передбачає результат, на Divine–Immortal — ні",
           "Як читати: точка — наскільки +1 зірка різниці рейтингу збільшує шанс на перемогу, лінія — 95% ДІ. Якщо лінія\n"
           "перетинає 0, впливу не видно. На вершині всі Immortal мають одне значення (36), тому рейтинг не розрізняє\n"
           "команди. Це обмеження методу: висновки про контроль рейтингу для цих рангів слабші.", -0.22)


# ---------------------------------------------------------------- figures from full histories

def fig_momentum(H):
    dev = {k: [] for k in range(-5, 6) if k}
    for w, t in H:
        st = signed_streaks(w)
        for i in range(len(w)):
            if t[i] < HISTORY_FROM or st[i] == 0:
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
    ax.set_xticks(ks, ["5+ пор.", "4", "3", "2", "1 пор.", "1 пер.", "2", "3", "4", "5+ пер."])
    ax.set_xlabel("Серія перед матчем:  ← поразки | перемоги →")
    ax.set_ylabel("Відхилення від свого рівня, п.п.")
    ax.text(-4.75, m[0], f"{m[0] * 100:+.1f} п.п.", va="center", color=INK, fontsize=10)
    ax.text(5, m[-1] + e[-1] + 0.004, f"{m[-1] * 100:+.1f} п.п.", ha="center", va="bottom", color=INK, fontsize=10)
    finish(fig, ax, "3_momentum.png", "3. «Форма»: результати злипаються в серії",
           f"Після серії поразок гравець виграє рідше за свій рівень, після перемог частіше. "
           f"{n:,} матчів, {len(H)} гравців".replace(f"{n:,}", f"{n:,}".replace(",", " ")),
           "Як читати: точка — наскільки частка перемог після такої серії відрізняється від звичайного рівня цього ж гравця\n"
           "(його ігри ±60 матчів навколо, без 10 найближчих). Риска — 95% ДІ. Якби матчі були незалежні, усі точки лежали б\n"
           "на нулі; якби рейтинг «повертав до 50%», після перемог точки були б нижче нуля. Ми бачимо зростання зліва направо.",
           -0.2)


def fig_streaks_vs_chance(H):
    recent = [w[t >= HISTORY_FROM] for w, t in H]
    observed = sum(count_loss_runs(w) for w in recent)
    rng = np.random.default_rng(0)
    shuffled = [sum(count_loss_runs(rng.permutation(w)) for w in recent) for _ in range(N_SHUFFLES)]
    p = (sum(s >= observed for s in shuffled) + 1) / (N_SHUFFLES + 1)
    fig, ax = plt.subplots(figsize=(8, 4.5))
    ax.hist(shuffled, bins=25, color=LIGHT_BLUE, edgecolor=SURF, linewidth=2)
    ax.axvline(observed, color=ORANGE, lw=2.5)
    ax.set_ylim(0, ax.get_ylim()[1] * 1.2)
    top = ax.get_ylim()[1] * 0.93
    ax.text(observed - 3, top, f"реально: {observed}", color=INK, ha="right", fontsize=10)
    ax.text(np.mean(shuffled), top, f"випадковість: ~{np.mean(shuffled):.0f}", color=INK2, ha="center", fontsize=10)
    ax.set_xlabel("Кількість серій з 5+ поразок поспіль"); ax.set_ylabel("Кількість симуляцій")
    finish(fig, ax, "4_streaks_vs_chance.png", "4. Довгих серій поразок більше, ніж дає випадковість",
           f"Реально {observed} серій, випадковість дає ~{np.mean(shuffled):.0f} "
           f"(+{(observed / np.mean(shuffled) - 1) * 100:.0f}%, p < {p:.3f})",
           f"Як читати: ми {N_SHUFFLES} разів перемішали результати кожного гравця (та сама кількість перемог і поразок,\n"
           "але випадковий порядок) і щоразу рахували серії з 5+ поразок — це блакитна гістограма. Помаранчева лінія —\n"
           "реальна кількість. Вона правіше за всі симуляції, тобто серії поразок — не просто невезіння.", -0.2)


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
        print("no cached match histories in data/raw_cache/players: figures 3 and 4 skipped")
        return
    print(f"cached histories: {len(H)} players")
    fig_momentum(H)
    fig_streaks_vs_chance(H)


if __name__ == "__main__":
    main()
