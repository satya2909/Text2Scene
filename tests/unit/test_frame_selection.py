from scenecheck.frame_selection import select_frames


def test_selects_endpoints_and_keyframes_within_budget():
    frames = select_frames(1, 240, [1, 107, 240], 12)

    assert {1, 107, 240} <= set(frames)
    assert frames == sorted(set(frames))
    assert len(frames) <= 12


def test_limits_dense_keyframes_to_the_requested_range_and_budget():
    frames = select_frames(10, 19, list(range(25)), 4)

    assert frames == [10, 13, 16, 19]


def test_covers_static_scenes_and_small_budgets():
    assert select_frames(25, 25, [], 12) == [25]
    assert select_frames(1, 240, [107], 1) == [1]
    assert select_frames(1, 240, [107], 0) == []


def test_uses_whole_short_range_and_ignores_out_of_range_keys():
    assert select_frames(-3, 1, [2, -4, -1, -1], 12) == [-3, -2, -1, 0, 1]
    assert select_frames(2, 1, [1], 12) == []
