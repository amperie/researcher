from researcher.titles import short_title


def test_research_titles():
    assert short_title("Use the pinned configuration to test donor-to-recipient packet transfer. Run the controls.") == "Donor-to-recipient packet transfer"
    assert short_title("Teacher calibration (α=1) · teacher-fresh-02") == "Teacher calibration (α=1)"
    assert short_title("Attempt 2 · teacher-fresh-02-revision") == "Attempt 2"
    assert short_title("qwen-smoke-" + "a" * 32) == "Qwen smoke"
    assert short_title("SPY intraday mean reversion") == "SPY intraday mean reversion"
