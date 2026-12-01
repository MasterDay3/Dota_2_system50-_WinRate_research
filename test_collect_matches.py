"""Checks for the pure helpers of collect_matches.py. Run: python3 test_collect_matches.py"""

import collect_matches as cm


def test_rank_to_scale():
    assert cm.rank_to_scale(11) == 1           # Herald 1
    assert cm.rank_to_scale(15) == 5           # Herald 5
    assert cm.rank_to_scale(21) == 6           # Guardian 1: one step above Herald 5
    assert cm.rank_to_scale(75) == 35          # Divine 5
    assert cm.rank_to_scale(80) == 36          # Immortal
    assert cm.rank_to_scale(None) is None
    assert cm.rank_to_scale(20) is None        # no star: not a valid medal
    assert cm.rank_to_scale(16) is None


def test_iso_to_unix():
    assert cm.iso_to_unix("1970-01-01T00:00:00.000Z") == 0
    assert cm.iso_to_unix("2026-08-01T00:00:00.000Z") == cm.PERIOD_START
    assert cm.iso_to_unix("2025-12-20T19:00:37.446Z") == 1766257237
    assert cm.iso_to_unix("2024-02-29T12:00:00Z") == 1709208000   # leap day


def test_rank_at_uses_only_entries_before_match():
    h = [{"time": "2026-11-11T10:00:00.000Z", "rank_tier": 22},
         {"time": "2026-11-20T10:00:00.000Z", "rank_tier": 31},
         {"time": "2026-11-12T10:00:00.000Z", "rank_tier": 23}]   # unsorted on purpose
    t15 = cm.iso_to_unix("2026-11-15T00:00:00Z")
    assert cm.rank_at(h, t15) == cm.rank_to_scale(23)
    assert cm.rank_at(h, cm.iso_to_unix("2026-11-25T00:00:00Z")) == cm.rank_to_scale(31)
    assert cm.rank_at(h, cm.iso_to_unix("2026-11-01T00:00:00Z")) is None   # before history
    assert cm.rank_at(h, cm.iso_to_unix("2026-11-20T10:00:00Z")) == cm.rank_to_scale(23)  # strict
    assert cm.rank_at([], t15) is None


def test_player_won():
    assert cm.player_won(0, True) == 1
    assert cm.player_won(4, False) == 0
    assert cm.player_won(128, False) == 1
    assert cm.player_won(132, True) == 0


def g(mid, t, win, radiant=True):
    return {"match_id": mid, "start_time": t, "player_slot": 0 if radiant else 128,
            "radiant_win": win if radiant else (None if win is None else not win),
            "lobby_type": 7}


def test_loss_streaks():
    # chronological: W L L (no result) L W L
    h = [g(6, 60, False), g(1, 10, True), g(3, 30, False, radiant=False), g(2, 20, False),
         g(4, 35, None), g(5, 50, True, radiant=False), g(7, 70, False)]
    # dire game 3: radiant_win=True -> loss; dire game 5: radiant_win=False -> win
    s = cm.loss_streaks(h)
    assert s[1] == 0
    assert s[2] == 0
    assert s[3] == 1
    assert s[5] == 2
    assert s[6] == 0
    assert s[7] == 1
    assert 4 not in s                      # game without result is ignored


def test_sample_matches_is_deterministic_and_filtered():
    h = [g(i, cm.PERIOD_START + i, True) for i in range(1, 40)]
    h.append(g(1000, cm.PERIOD_START - 1, True))                       # before period
    h.append({**g(1001, cm.PERIOD_START + 5, True), "lobby_type": 0})  # not ranked
    a = cm.sample_matches(h, 42, 20)
    assert len(a) == 20
    assert a == cm.sample_matches(list(reversed(h)), 42, 20)
    assert all(x["match_id"] < 1000 for x in a)
    assert [x["match_id"] for x in cm.sample_matches(h, 42, 5)] == [x["match_id"] for x in a[:5]]


def test_sample_matches_since_first_rating():
    h = [g(i, cm.PERIOD_START + i * 100, True) for i in range(1, 11)]
    ratings = [{"time": "2026-08-01T00:10:00Z", "rank_tier": 33},   # = PERIOD_START + 600
               {"time": "2026-08-01T00:05:00Z", "rank_tier": 32}]   # earliest: + 300
    since = cm.first_rating_time(ratings)
    assert since == cm.PERIOD_START + 300
    assert cm.first_rating_time([]) is None
    picked = cm.sample_matches(h, 1, 20, since)
    assert sorted(x["match_id"] for x in picked) == [4, 5, 6, 7, 8, 9, 10]
    assert all(cm.rank_at(ratings, x["start_time"]) is not None for x in picked)


def test_rank_at_empty_history_uses_unchanged_current_rank():
    t = cm.iso_to_unix("2026-09-01T00:00:00Z")
    assert cm.rank_at([], t, 42) == cm.rank_to_scale(42)
    assert cm.rank_at([], t, None) is None
    later = [{"time": "2026-10-01T00:00:00Z", "rank_tier": 43}]
    assert cm.rank_at(later, t, 43) is None      # history exists but starts after the match


def test_rate_side_early_stop():
    t = cm.iso_to_unix("2026-09-01T00:00:00Z")
    histories = {
        2: [{"time": "2026-08-01T00:00:00Z", "rank_tier": 33}],   # rated from history
        3: [],                                                    # unchanged -> current rank
        5: [{"time": "2026-10-01T00:00:00Z", "rank_tier": 33}],   # history starts too late
    }

    class FakeClient:
        calls = 0

        def get(self, endpoint, params=None, cache_key=None, trim=None):
            FakeClient.calls += 1
            return histories[int(endpoint.split("/")[2])]

    rated = {"account_id": 2, "rank_tier": 34}
    unchanged = {"account_id": 3, "rank_tier": 41}
    late = {"account_id": 5, "rank_tier": 33}
    no_rank = {"account_id": 6, "rank_tier": None}
    anon = {"account_id": None, "rank_tier": 33}

    stats = {"rated_from_history": 0, "rated_from_unchanged": 0}
    r, unknown, ok = cm.rate_side(FakeClient(), [rated, unchanged, late, rated], t, 3, stats)
    assert ok and unknown == 1 and r == [13, 16, 13]
    assert stats == {"rated_from_history": 2, "rated_from_unchanged": 1}

    FakeClient.calls = 0
    r, unknown, ok = cm.rate_side(FakeClient(), [no_rank, anon, rated, rated], t, 3)
    assert not ok and unknown == 2 and r == []
    assert FakeClient.calls == 0      # no requests for players without id/rank, early stop


def test_shards_cover_all_players_once():
    players = list(range(100, 117))
    parts = [cm.shard_players(players, k, 3) for k in (1, 2, 3)]
    assert sorted(sum(parts, [])) == players
    assert parts[1][:2] == [101, 104]
    assert cm.parse_shard("2/3") == (2, 3)
    for bad in ("0/3", "4/3"):
        try:
            cm.parse_shard(bad)
        except ValueError:
            continue
        raise AssertionError(bad)


def test_interleave_keeps_every_medal_in_every_shard():
    assert cm.interleave([[1, 2, 3], [10], [20, 21]]) == [1, 10, 20, 2, 21, 3]
    assert cm.interleave([]) == []
    groups = [[(m, i) for i in range(24)] for m in range(1, 9)]       # 8 medals x 24 players
    players = cm.interleave(groups)
    for k in (1, 2, 3):
        part = cm.shard_players(players, k, 3)
        assert len(part) == 64
        assert {m for m, _ in part[:8]} == set(range(1, 9))           # first 8 already span all medals


def test_batch_paths_and_existing_batches(tmp="test_batches_dir"):
    assert cm.batch_paths(1, "d") == (cm.os.path.join("d", "focal_players.csv"), "shard")
    assert cm.batch_paths(2, "d") == (cm.os.path.join("d", "focal_players_b2.csv"), "b2_shard")
    cm.os.makedirs(tmp, exist_ok=True)
    try:
        assert cm.existing_batches(tmp) == []
        for b in (1, 2):
            cm.write_players([(b * 10, 33), (b * 10 + 1, 34)], cm.batch_paths(b, tmp)[0])
        assert cm.existing_batches(tmp) == [1, 2]
        assert cm.read_players(cm.batch_paths(2, tmp)[0]) == [20, 21]
    finally:
        for name in cm.os.listdir(tmp):
            cm.os.remove(cm.os.path.join(tmp, name))
        cm.os.rmdir(tmp)


def test_claimed_tail():
    files = ["b2_shard2of3.csv", "b2_shard2of3_tail24.csv", "b2_shard2of3_tail24_stats.json",
             "shard2of3_tail10.csv", "b2_shard3of3_tail30.csv", "b2_shard2of3_tailx.csv"]
    assert cm.claimed_tail(files, "b2_shard", 2, 3) == 24
    assert cm.claimed_tail(files, "shard", 2, 3) == 10      # batch 1 prefix does not match b2_ files
    assert cm.claimed_tail(files, "b2_shard", 1, 3) == 0


def test_dedupe_rows():
    rows = [{"account_id": 1, "match_id": 5, "win": 1}, {"account_id": 2, "match_id": 5, "win": 0},
            {"account_id": 1, "match_id": 5, "win": 0}]
    assert cm.dedupe_rows(rows) == rows[:2]


def test_csv_roundtrip(tmp="test_roundtrip.csv"):
    row = {"match_id": 1, "account_id": 2, "start_time": 3, "duration": 4, "win": 1,
           "own_rating": None, "team_rating": 12.5, "opp_rating": 13.25, "rating_diff": -0.75,
           "n_team_rated": 4, "n_opp_rated": 3, "loss_streak": 2, "party_size": 1}
    try:
        cm.write_csv([row], tmp)
        assert cm.read_csv(tmp) == [row]
    finally:
        cm.os.remove(tmp)


def test_backoff_delay():
    assert [cm.backoff_delay(i) for i in range(cm.MAX_ATTEMPTS)] == [2, 4, 8, 16, 32, 64, 120, 120]
    assert cm.backoff_delay(0, "30") == 30
    assert cm.backoff_delay(0, "9999") == 300
    assert cm.backoff_delay(3, "soon") == 16


def test_quantile_and_pearson():
    xs = [1, 2, 3, 4, 5]
    assert cm.quantile(xs, 0.5) == 3
    assert cm.quantile(xs, 0.25) == 2
    assert cm.quantile([1, 2], 0.5) == 1.5
    assert abs(cm.pearson([1, 2, 3], [2, 4, 6]) - 1) < 1e-12
    assert abs(cm.pearson([1, 2, 3], [3, 2, 1]) + 1) < 1e-12


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
        print("ok", t.__name__)
    print(f"{len(tests)} tests passed")
