from scenecheck.verification import compare_frame_checks


def test_frame_check_comparison_marks_improvement_regression_and_unknown():
    before = {1: "outside", 2: "inside", 3: "unknown"}
    after = {1: "inside", 2: "outside", 3: "inside"}
    result = compare_frame_checks(before, after)
    assert result["improvements"] == [1]
    assert result["regressions"] == [2]
    assert result["unknowns"] == [3]
