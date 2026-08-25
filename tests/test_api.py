"""Tests for the parts that are easy to get quietly wrong.

Nothing here touches Home Assistant — these exercise the normalisation and the
interval arithmetic, which is where the real risk lives. The DST cases are the
point of the file: they are the two nights a year when index-based code picks
the wrong price and nobody notices until the bill arrives.
"""

from __future__ import annotations

import importlib.util
import sys
import types
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

# The integration's __init__ imports Home Assistant, and none of the logic under
# test needs it. So we mount const.py and api.py under a synthetic package
# instead — that satisfies api.py's `from .const import ...` without installing
# Home Assistant, and keeps the suite running in about a second anywhere.
_SRC = Path(__file__).resolve().parent.parent / "custom_components" / "nordic_price"

_pkg = types.ModuleType("_np")
_pkg.__path__ = [str(_SRC)]
sys.modules["_np"] = _pkg


def _load(name: str):
    spec = importlib.util.spec_from_file_location(f"_np.{name}", _SRC / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[f"_np.{name}"] = module
    spec.loader.exec_module(module)
    return module


_load("const")
_api = _load("api")

GridSlot = _api.GridSlot
PriceData = _api.PriceData
Slot = _api.Slot
_parse = _api._parse


def slot(start: str, end: str, total: float = 100.0, tomorrow: bool = False) -> Slot:
    return Slot(
        start=_parse(start), end=_parse(end), total=total, spot=total, tomorrow=tomorrow
    )


def grid(start: str, end: str, ore: float, period: str | None = None) -> GridSlot:
    return GridSlot(start=_parse(start), end=_parse(end), ore=ore, period=period)


def test_offset_is_preserved_not_normalised_to_utc():
    """A timestamp that loses its offset loses the only thing that disambiguates
    the repeated hour in October."""
    parsed = _parse("2026-10-25T02:00:00+02:00")
    assert parsed.utcoffset() == timedelta(hours=2)
    assert parsed.hour == 2


def test_slot_at_picks_the_interval_containing_the_instant():
    data = PriceData(
        slots=[
            slot("2026-08-26T10:00:00+02:00", "2026-08-26T11:00:00+02:00", 50.0),
            slot("2026-08-26T11:00:00+02:00", "2026-08-26T12:00:00+02:00", 70.0),
        ],
        raw={},
        grid=[],
    )
    assert data.slot_at(_parse("2026-08-26T10:30:00+02:00")).total == 50.0
    # Boundaries are half-open: the end instant belongs to the next interval.
    assert data.slot_at(_parse("2026-08-26T11:00:00+02:00")).total == 70.0
    assert data.slot_at(_parse("2026-08-26T09:59:59+02:00")) is None


def test_slot_at_matches_across_a_different_offset():
    """The caller's tzinfo need not match the data's — comparison is by instant."""
    data = PriceData(
        slots=[slot("2026-08-26T10:00:00+02:00", "2026-08-26T11:00:00+02:00", 50.0)],
        raw={},
        grid=[],
    )
    same_instant_in_utc = datetime(2026, 8, 26, 8, 30, tzinfo=timezone.utc)
    assert data.slot_at(same_instant_in_utc).total == 50.0


def test_spring_forward_the_hour_that_does_not_exist():
    """29 March 2026: at 02:00 CET the clock jumps to 03:00 CEST, so 02 never
    happens and the day is 23 hours long.

    The interesting slot is the one spanning the jump. Written as the API emits
    it, its start and end carry *different* offsets — 01:00+01:00 to
    03:00+02:00 — which looks like a two-hour gap on the clock but is exactly
    one hour as an instant. Anything comparing clock fields gets this wrong;
    comparing instants gets it right.
    """
    across_the_jump = slot("2026-03-29T01:00:00+01:00", "2026-03-29T03:00:00+02:00", 10.0)
    assert across_the_jump.end - across_the_jump.start == timedelta(hours=1)

    before = slot("2026-03-29T00:00:00+01:00", "2026-03-29T01:00:00+01:00", 5.0)
    after = slot("2026-03-29T03:00:00+02:00", "2026-03-29T04:00:00+02:00", 20.0)
    for earlier, later in ((before, across_the_jump), (across_the_jump, after)):
        assert earlier.end == later.start, "series must stay contiguous across the jump"

    data = PriceData(slots=[before, across_the_jump, after], raw={}, grid=[])
    # 01:30+01:00 is inside the slot that spans the jump.
    assert data.slot_at(_parse("2026-03-29T01:30:00+01:00")).total == 10.0
    # 02:30 CEST is the same instant as 01:30 CET — still that same slot.
    assert data.slot_at(_parse("2026-03-29T02:30:00+02:00")).total == 10.0


def test_fall_back_day_has_25_hours_and_both_02_are_distinct():
    """25 October 2026: 03:00 CEST falls back to 02:00 CET, so 02 occurs twice.

    The two 02:00 intervals are different instants an hour apart, and only the
    offset tells them apart. This is precisely what breaks when code stores or
    compares naive clock hours.
    """
    first_02 = slot("2026-10-25T02:00:00+02:00", "2026-10-25T03:00:00+02:00", 10.0)
    second_02 = slot("2026-10-25T02:00:00+01:00", "2026-10-25T03:00:00+01:00", 90.0)

    assert first_02.start != second_02.start
    assert second_02.start - first_02.start == timedelta(hours=1)

    data = PriceData(slots=[first_02, second_02], raw={}, grid=[])
    assert data.slot_at(_parse("2026-10-25T02:30:00+02:00")).total == 10.0
    assert data.slot_at(_parse("2026-10-25T02:30:00+01:00")).total == 90.0


def test_next_grid_change_finds_the_next_different_rate():
    data = PriceData(
        slots=[],
        raw={},
        grid=[
            grid("2026-08-26T00:00:00+02:00", "2026-08-26T01:00:00+02:00", 16.99, "Natt"),
            grid("2026-08-26T01:00:00+02:00", "2026-08-26T02:00:00+02:00", 16.99, "Natt"),
            grid("2026-08-26T02:00:00+02:00", "2026-08-26T03:00:00+02:00", 28.99, "Dag"),
        ],
    )
    change = data.next_grid_change(_parse("2026-08-26T00:30:00+02:00"))
    assert change is not None
    # Not 01:00 — that is the same rate. The next *change* is at 02:00.
    assert change.start == _parse("2026-08-26T02:00:00+02:00")
    assert change.ore == 28.99


def test_next_grid_change_crosses_midnight_into_tomorrow():
    """During the last hour of the day the next change is tomorrow's — the case
    that would otherwise report 'no upcoming change' to an automation waiting
    for the night rate."""
    data = PriceData(
        slots=[],
        raw={},
        grid=[
            grid("2026-08-26T23:00:00+02:00", "2026-08-27T00:00:00+02:00", 28.99, "Dag"),
            grid("2026-08-27T00:00:00+02:00", "2026-08-27T01:00:00+02:00", 16.99, "Natt"),
        ],
    )
    change = data.next_grid_change(_parse("2026-08-26T23:30:00+02:00"))
    assert change is not None
    assert change.ore == 16.99
    assert change.start == _parse("2026-08-27T00:00:00+02:00")


def test_next_grid_change_is_none_when_the_rate_never_varies():
    data = PriceData(
        slots=[],
        raw={},
        grid=[
            grid("2026-08-26T00:00:00+02:00", "2026-08-26T01:00:00+02:00", 21.52),
            grid("2026-08-26T01:00:00+02:00", "2026-08-26T02:00:00+02:00", 21.52),
        ],
    )
    assert data.next_grid_change(_parse("2026-08-26T00:30:00+02:00")) is None


def test_today_and_tomorrow_split_on_the_flag_not_on_the_date():
    data = PriceData(
        slots=[
            slot("2026-08-26T23:00:00+02:00", "2026-08-27T00:00:00+02:00", 10.0),
            slot("2026-08-27T00:00:00+02:00", "2026-08-27T01:00:00+02:00", 20.0, tomorrow=True),
        ],
        raw={},
        grid=[],
    )
    assert [s.total for s in data.today()] == [10.0]
    assert [s.total for s in data.tomorrow()] == [20.0]


@pytest.mark.parametrize("moment", ["2026-08-26T00:00:00+02:00", "2026-08-26T23:59:59+02:00"])
def test_grid_at_returns_none_outside_the_plan(moment):
    data = PriceData(
        slots=[],
        raw={},
        grid=[grid("2026-08-27T00:00:00+02:00", "2026-08-27T01:00:00+02:00", 16.99)],
    )
    assert data.grid_at(_parse(moment)) is None
