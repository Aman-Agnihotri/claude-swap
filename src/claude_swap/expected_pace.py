"""Expected usage pace: where a window's usage would be on an even burn.

A fork customization: the TUI account card marks each 5h, 7d and per-model
weekly bar at the share of that window that has elapsed (``usage_bars``'s
``BAR_EXPECTED`` glyph) and prints the share as ``exp NN%`` after the
figure, so actual and expected usage read side by side.

The figure is ``pace.compute_pace``'s ``expected_pct`` with the post-reset
suppression turned off: the marker is a reference point rather than a
warning, so it is drawn from the first minute of a window. Like the
``(ahead of pace)`` marker it is measured at the snapshot's ``fetched_at``,
the moment the bar's percentage was measured, so a stale bar and its marker
describe the same instant.

There is no expected figure, and so no marker, for:

* the spend (``$$``) row: a monetary limit has no fixed period to pace
  against;
* a refused header probe, and any label that names no usage window;
* a window without a figure, without a readable ``resets_at``, or whose
  reset has passed (``oauth.window_reset_passed``): its stored figure
  describes a window that has ended;
* a measurement without ``fetched_at``.
"""

from __future__ import annotations

from claude_swap import oauth, pace
from claude_swap.oauth import FIVE_HOUR_LABEL

FIVE_HOUR_PERIOD_S = 5 * 3600.0

# Row labels that never carry an expected figure: the spend row and the
# refused-probe row of ``tui.widgets.usage_rows``.
_UNPACED_LABELS = frozenset({"$$", "probe"})


def _window_and_period(last_good: dict, label: str) -> tuple[dict | None, float]:
    """The window a card row's ``label`` names, and that window's period."""
    if label == FIVE_HOUR_LABEL:
        return last_good.get("five_hour"), FIVE_HOUR_PERIOD_S
    if label == "7d":
        return last_good.get("seven_day"), pace.WEEKLY_PERIOD_S
    for window in last_good.get("scoped") or []:
        if isinstance(window, dict) and window.get("name") == label:
            return window, pace.WEEKLY_PERIOD_S
    return None, pace.WEEKLY_PERIOD_S


def expected_pct(
    last_good: dict | None,
    label: str,
    *,
    fetched_at: float | None,
    now: float,
) -> float | None:
    """Expected usage, 0-100, of the window behind the card row ``label``, or
    None when the row has none (module docstring)."""
    if not isinstance(last_good, dict) or label in _UNPACED_LABELS:
        return None
    window, period_s = _window_and_period(last_good, label)
    if not isinstance(window, dict) or oauth.window_reset_passed(window, now):
        return None
    result = pace.compute_pace(
        window,
        fetched_at=fetched_at,
        period_s=period_s,
        suppress_after_reset_s=0.0,
    )
    return result.expected_pct if result else None


def expected_text(expected: float) -> str:
    """The figure as the card prints it after the row's percentage: ``"  exp 57%"``."""
    return f"  exp {expected:.0f}%"
