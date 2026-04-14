from claudevgarmin.utils.time_parse import format_seconds, parse_time_to_seconds


def test_parse_hms():
    assert parse_time_to_seconds("2:59:30") == 10_770


def test_parse_ms():
    assert parse_time_to_seconds("42:15") == 2_535


def test_parse_raw_seconds():
    assert parse_time_to_seconds("90") == 90


def test_format_seconds_under_hour():
    assert format_seconds(75) == "1:15"


def test_format_seconds_over_hour():
    assert format_seconds(3723) == "1:02:03"
