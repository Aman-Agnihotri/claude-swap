"""Tests for the expected usage pace marker (``expected_pace``) and where the
TUI draws it."""

from __future__ import annotations

import re
import time
import tomllib
from datetime import datetime, timezone
from pathlib import Path

import pytest

from claude_swap import expected_pace, update_check
from claude_swap.json_output import USAGE_TOKEN_EXPIRED
from claude_swap.models import AccountSnapshot
from claude_swap.tui.widgets import account_card_text, usage_bar
from claude_swap.usage_bars import BAR_EXPECTED, BAR_TICK, Palette, bar_cells
from claude_swap.usage_store import STALE_OK_S, UsageEntry

NOW = 1_700_000_000.0  # fixed epoch; positive offsets keep Windows' fromtimestamp happy
HOUR = 3600.0
DAY = 86400.0


def window(pct, reset_ts):
    return {
        "pct": pct,
        "resets_at": datetime.fromtimestamp(reset_ts, timezone.utc).isoformat(),
    }


def expected(usage, label, *, fetched_at=NOW, now=NOW):
    return expected_pace.expected_pct(usage, label, fetched_at=fetched_at, now=now)


# -- expected_pct ------------------------------------------------------------


class TestExpectedPct:
    def test_five_hour_expected_pace(self):
        # 1h left of 5h -> 4h elapsed -> 80%.
        usage = {"five_hour": window(27, NOW + HOUR)}
        assert expected(usage, "5h") == pytest.approx(80)

    def test_weekly_expected_pace(self):
        usage = {"seven_day": window(90, NOW + 2 * DAY)}
        assert expected(usage, "7d") == pytest.approx(5 / 7 * 100)

    def test_scoped_weekly_expected_pace(self):
        usage = {"scoped": [{"name": "Fable", **window(40, NOW + 3 * DAY)}]}
        assert expected(usage, "Fable") == pytest.approx(4 / 7 * 100)

    def test_scoped_window_is_found_among_several(self):
        usage = {
            "scoped": [
                {"name": "Opus", **window(10, NOW + 6 * DAY)},
                {"name": "Fable", **window(40, NOW + 3 * DAY)},
            ]
        }
        assert expected(usage, "Opus") == pytest.approx(1 / 7 * 100)
        assert expected(usage, "Fable") == pytest.approx(4 / 7 * 100)

    def test_missing_reset_is_safe(self):
        assert expected({"five_hour": {"pct": 30}}, "5h") is None

    def test_unreadable_reset_is_safe(self):
        assert expected({"seven_day": {"pct": 30, "resets_at": "soon"}}, "7d") is None

    def test_spend_has_no_expected_pace(self):
        # Even a spend window with a reset time: money has no pace.
        usage = {"spend": {**window(50, NOW + DAY), "used": 5.0, "limit": 10.0}}
        assert expected(usage, "$$") is None

    def test_probe_and_unknown_labels_have_none(self):
        usage = {"rejected": window(100, NOW + HOUR)}
        assert expected(usage, "probe") is None
        assert expected(usage, "Nope") is None

    @pytest.mark.parametrize("last_good", [None, {}, "garbage"])
    def test_no_measurement_has_none(self, last_good):
        assert expected(last_good, "5h") is None

    def test_window_without_a_figure_has_none(self):
        usage = {"five_hour": {"pct": None, "resets_at": window(0, NOW + HOUR)["resets_at"]}}
        assert expected(usage, "5h") is None

    def test_no_fetched_at_has_none(self):
        usage = {"five_hour": window(27, NOW + HOUR)}
        assert expected(usage, "5h", fetched_at=None) is None

    def test_passed_reset_has_none(self):
        # The stored figure belongs to a window that has ended.
        usage = {"seven_day": window(90, NOW - HOUR)}
        assert expected(usage, "7d", fetched_at=NOW - 2 * HOUR) is None

    def test_stale_measurement_is_paced_at_fetched_at(self):
        # Measured 2h ago, 3h before the 5h reset: expected is 40% as of the
        # measurement, not the 80% the wall clock would give.
        usage = {"five_hour": window(27, NOW + HOUR)}
        assert expected(usage, "5h", fetched_at=NOW - 2 * HOUR) == pytest.approx(40)

    def test_not_suppressed_right_after_a_weekly_reset(self):
        # pace.compute_pace hides "(ahead of pace)" for a day after a reset;
        # the expected marker is a reference point, so it still shows.
        usage = {"seven_day": window(5, NOW + 7 * DAY - HOUR)}
        assert expected(usage, "7d") == pytest.approx(HOUR / (7 * DAY) * 100)

    def test_expected_text(self):
        assert expected_pace.expected_text(57.4) == "  exp 57%"
        assert expected_pace.expected_text(100.0) == "  exp 100%"


# -- bar glyphs ----------------------------------------------------------------


class TestBarCells:
    def test_expected_marker_position(self):
        assert bar_cells(25, 20, expected=50).plain[10] == BAR_EXPECTED

    def test_marker_on_the_fill(self):
        bar = bar_cells(80, 20, expected=50).plain
        assert bar[10] == BAR_EXPECTED and bar.count(BAR_EXPECTED) == 1

    def test_threshold_takes_priority(self):
        bar = bar_cells(25, 20, threshold=50, expected=50).plain
        assert bar[10] == BAR_TICK
        assert BAR_EXPECTED not in bar

    def test_both_markers_when_apart(self):
        bar = bar_cells(25, 20, threshold=90, expected=50).plain
        assert bar[18] == BAR_TICK and bar[10] == BAR_EXPECTED

    @pytest.mark.parametrize(
        "value, cell", [(0, 0), (100, 19), (150, 19), (-5, 0)]
    )
    def test_marker_clamped_to_the_bar(self, value, cell):
        bar = bar_cells(25, 20, expected=value).plain
        assert len(bar) == 20 and bar[cell] == BAR_EXPECTED

    def test_no_expected_is_the_plain_bar(self):
        plain = bar_cells(47, 20, threshold=90)
        assert bar_cells(47, 20, threshold=90, expected=None) == plain
        assert BAR_EXPECTED not in plain.plain

    def test_unknown_usage_has_no_marker(self):
        assert BAR_EXPECTED not in bar_cells(None, 20, expected=50).plain

    def test_stale_marker_is_dimmed(self):
        bar = bar_cells(25, 20, expected=50, stale=True)
        styles = [str(span.style) for span in bar.spans if span.start == 10]
        assert styles and all("dim" in style for style in styles)


class TestUsageBar:
    def test_expected_percentage_displayed(self):
        result = usage_bar("7d", 25, None, 20, expected=50).plain
        assert "25%" in result
        assert "exp 50%" in result
        assert result.index("25%") < result.index("exp 50%")

    def test_figure_hidden_keeps_the_marker(self):
        result = usage_bar("7d", 25, None, 20, expected=50, show_expected=False).plain
        assert "exp" not in result and BAR_EXPECTED in result

    def test_unknown_usage_shows_no_expected(self):
        result = usage_bar("5h", None, None, 20, expected=50).plain
        assert "usage unknown" in result and "exp" not in result

    def test_without_expected_matches_upstream(self):
        assert usage_bar("5h", 47, "resets 2h", 20) == usage_bar(
            "5h", 47, "resets 2h", 20, expected=None
        )


# -- the TUI card --------------------------------------------------------------


def _iso_in(seconds: float) -> str:
    return datetime.fromtimestamp(time.time() + seconds, timezone.utc).isoformat()


def make_account(last_good=None, *, age_s=5.0, sentinel=None) -> AccountSnapshot:
    if last_good is None:
        last_good = {
            "five_hour": {"pct": 30.0, "resets_at": _iso_in(HOUR)},
            "seven_day": {"pct": 20.0, "resets_at": _iso_in(3 * DAY)},
            "scoped": [{"name": "Fable", "pct": 10.0, "resets_at": _iso_in(2 * DAY)}],
            "spend": {
                "used": 12.5,
                "limit": 50.0,
                "pct": 25.0,
                "currency": "USD",
                "resets_at": _iso_in(2 * HOUR),
            },
        }
    entry = (
        UsageEntry(sentinel=sentinel)
        if sentinel
        else UsageEntry(last_good=last_good, fetched_at=time.time() - age_s, age_s=age_s)
    )
    return AccountSnapshot(
        number="1",
        email="user1@example.com",
        org_name="",
        org_uuid="",
        is_active=True,
        kind="oauth",
        switchable=True,
        usage=entry,
    )


def _row(card: str, label: str) -> str:
    return next(line for line in card.splitlines() if line.strip().startswith(label + " "))


_EXP_RE = re.compile(r"  exp \d+%")


class TestCard:
    def test_paced_rows_carry_marker_and_figure(self):
        card = account_card_text(make_account(), 120).plain
        # 1h left of 5h -> 80%; 3 of 7 days left -> 57%; 2 days left -> 71%.
        assert "exp 80%" in _row(card, "5h")
        assert "exp 57%" in _row(card, "7d")
        assert "exp 71%" in _row(card, "Fable")
        for label in ("5h", "7d", "Fable"):
            assert BAR_EXPECTED in _row(card, label)

    def test_spend_row_has_neither(self):
        row = _row(account_card_text(make_account(), 120).plain, "$$")
        assert "exp" not in row and BAR_EXPECTED not in row

    def test_switch_line_wins_the_shared_cell(self):
        # Expected 80% on the 5h row and a switch line at 80%: one tick, no marker.
        row = _row(account_card_text(make_account(), 120, threshold=80).plain, "5h")
        assert BAR_TICK in row and BAR_EXPECTED not in row
        assert "exp 80%" in row

    def test_passed_window_has_no_expected(self):
        acc = make_account(
            {"five_hour": {"pct": 99.0, "resets_at": _iso_in(-HOUR)}}, age_s=2 * HOUR
        )
        row = _row(account_card_text(acc, 120).plain, "5h")
        assert "usage unknown" in row and "exp" not in row and BAR_EXPECTED not in row

    def test_sentinel_card_has_no_expected(self):
        card = account_card_text(make_account(sentinel=USAGE_TOKEN_EXPIRED), 120).plain
        assert not _EXP_RE.search(card) and BAR_EXPECTED not in card

    def test_stale_card_still_paced(self):
        acc = make_account(age_s=STALE_OK_S + 600)
        assert "exp" in _row(account_card_text(acc, 120).plain, "7d")

    @pytest.mark.parametrize("width", range(30, 131, 4))
    def test_upstream_layout_is_unchanged(self, width, monkeypatch):
        # The customization only adds: drop every "  exp NN%" and the card is
        # upstream's card, cell for cell, apart from the marker glyph itself.
        acc = make_account()
        # Both renders must see the same countdown; wall-clock ticks can
        # otherwise change e.g. "2h" into "1h 59m" between comparisons.
        now = time.time()
        card = account_card_text(acc, width, now=now).plain
        monkeypatch.setattr(expected_pace, "expected_pct", lambda *a, **k: None)
        upstream = account_card_text(acc, width, now=now).plain
        lines, base = card.splitlines(), upstream.splitlines()
        assert len(lines) == len(base)
        for line, plain in zip(lines, base):
            stripped = _EXP_RE.sub("", line)
            assert len(stripped) == len(plain)
            assert all(
                a == b or a == BAR_EXPECTED for a, b in zip(stripped, plain)
            ), (line, plain)
            # The figure only fills columns upstream leaves free.
            if _EXP_RE.search(line):
                assert len(line) <= width

    def test_figure_dropped_before_upstream_text_when_narrow(self):
        # At 40 columns a 7d row has no room for "exp NN%"; the marker stays.
        row = _row(account_card_text(make_account(), 40).plain, "7d")
        assert "exp" not in row and BAR_EXPECTED in row


# -- version metadata ------------------------------------------------------------


class TestForkVersion:
    def test_installed_version_matches_pyproject(self):
        from claude_swap import __version__

        pyproject = Path(__file__).resolve().parents[1] / "pyproject.toml"
        declared = tomllib.loads(pyproject.read_text(encoding="utf-8"))["project"]["version"]
        assert __version__ == declared

    def test_local_label_does_not_trigger_an_update_notice(self):
        assert not update_check._is_newer("1.6.0", "1.6.0+aman.1")
        assert update_check._is_newer("1.6.1", "1.6.0+aman.1")
        assert update_check._is_newer("1.7.0b1", "1.7.0b1+aman.1") is False
