"""Checks for history_features.py. Run: python3 test_history_features.py"""

import history_features as hf


def game(mid, t, win, duration=1800):
    return {"match_id": mid, "start_time": t, "duration": duration, "player_slot": 0, "radiant_win": bool(win)}


def test_features_streaks_pause_and_baseline():
    hours = 3600
    games = [game(i, i * 10 * hours, w) for i, w in enumerate([1, 1, 0, 1, 1, 1, 0, 0])]
    games.append(game(99, 8 * 10 * hours, 1))
    f = hf.features(games, 99)
    assert f["loss_streak_check"] == 2 and f["win_streak"] == 0
    assert f["pause_h"] == round((10 * hours - 1800) / 3600, 3)
    assert f["games_24h"] == 2                       # the games 10 h and 20 h before
    assert f["n_baseline"] == 0 and f["baseline_wr"] is None    # all within the +-10 window
    f = hf.features(games, 6)
    assert f["win_streak"] == 3 and f["loss_streak_check"] == 0
    assert hf.features(games, 12345) is None


def test_baseline_leaves_out_the_window():
    games = [game(i, i * 100, i % 2) for i in range(40)]
    f = hf.features(games, 20)
    assert f["n_baseline"] == 40 - 21               # games 10..30 are left out
    rest = [i % 2 for i in range(40) if abs(i - 20) > 10]
    assert f["baseline_wr"] == round(sum(rest) / len(rest), 4)


def test_results_row_and_merge():
    games = [game(1, 100, 1), game(2, 200, 0), game(3, 300, 1)]
    r = hf.results_row(7, games, since=150)
    assert r == {"account_id": 7, "first_start": 200, "last_start": 300, "n_games": 2, "results": "01"}
    assert hf.results_row(7, games, since=1000) is None
    longer = dict(r, n_games=3, results="101")
    assert hf.merge_results([r], [longer]) == [longer]
    assert hf.merge_results([longer], [r]) == [longer]
    other = dict(r, account_id=5)
    assert [x["account_id"] for x in hf.merge_results([r], [other])] == [5, 7]


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
        print("ok", t.__name__)
    print(f"{len(tests)} tests passed")
