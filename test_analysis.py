"""Checks for the pure helpers of analysis.py. Run: python3 test_analysis.py"""

import analysis as an


def row(**kw):
    base = {"match_id": 1, "account_id": 2, "win": 1, "own_rating": 20, "team_rating": 18.0,
            "opp_rating": 19.0, "rating_diff": -1.0, "n_team_rated": 4, "n_opp_rated": 5, "loss_streak": 0}
    base.update(kw)
    return base


def test_derive_full_team():
    r = an.derive(row())
    assert abs(r["full_diff"] - ((4 * 18 + 20) / 5 - 19)) < 1e-12     # 18.4 - 19 = -0.6
    assert r["mate_gap"] == -2.0 and r["opp_gap"] == -1.0
    assert r["after_streak"] == 0


def test_derive_partial_team_and_streak():
    r = an.derive(row(n_team_rated=3, team_rating=10.0, own_rating=14, opp_rating=11.0, loss_streak=3))
    assert abs(r["full_diff"] - ((3 * 10 + 14) / 4 - 11)) < 1e-12     # 11 - 11 = 0
    assert r["after_streak"] == 1
    assert an.derive(row(loss_streak=2))["after_streak"] == 0


def test_derive_missing_own_rating():
    r = an.derive(row(own_rating=None))
    assert r["full_diff"] is None and r["mate_gap"] is None and r["opp_gap"] is None


def test_win_rate_bins():
    b = an.win_rate_bins([-3, -1.5, -1.2, 0.2, 5], [0, 1, 0, 1, 1], [-10, -2, 0, 10])
    assert [(x[0], x[1], x[2], x[3]) for x in b] == [(-10, -2, 1, 0.0), (-2, 0, 2, 0.5), (0, 10, 2, 1.0)]
    assert abs(b[1][4] - 1.96 * (0.25 / 2) ** 0.5) < 1e-12
    assert an.win_rate_bins([1], [1], [-2, -1, 0]) == []               # empty bins skipped


def test_split_is_deterministic():
    rows = [row(match_id=m, account_id=a) for m in range(200) for a in (1, 2)]
    share = sum(an.in_train(r) for r in rows) / len(rows)
    assert 0.6 < share < 0.8
    assert [an.in_train(r) for r in rows] == [an.in_train(r) for r in rows]


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
        print("ok", t.__name__)
    print(f"{len(tests)} tests passed")
