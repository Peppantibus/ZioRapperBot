from bot.music.formatting import format_duration


def test_format_duration_unknown() -> None:
    assert format_duration(None) == "Unknown"
    assert format_duration(-1) == "Unknown"


def test_format_duration_mm_ss() -> None:
    assert format_duration(0) == "0:00"
    assert format_duration(59) == "0:59"
    assert format_duration(61) == "1:01"


def test_format_duration_hh_mm_ss() -> None:
    assert format_duration(3600) == "1:00:00"
    assert format_duration(3661) == "1:01:01"
