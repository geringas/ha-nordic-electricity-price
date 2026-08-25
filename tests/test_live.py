"""Smoke test against the live APIs. Opt-in: `pytest -m live`.

Every other test mocks the HTTP layer. That proves the wiring but not that the
real payloads still have the shape the code expects — which is the thing that
breaks silently when an upstream renames a field.

Deliberately *not* run through Home Assistant: its test harness blocks sockets
on purpose, and the HA wiring is already covered by tests/integration. What is
uncovered without this file is the parsing of real responses, and that needs no
Home Assistant to check.

Kept out of the default run so CI never goes red because someone else's server
had a bad minute.

Run these in an environment WITHOUT Home Assistant installed. Its test plugin
disables sockets outright, and no flag reliably puts them back:

    pip install pytest pytest-asyncio aiohttp
    pytest tests/test_live.py -m live
"""

from __future__ import annotations

import importlib.util
import sys
import types
from datetime import datetime
from pathlib import Path

import pytest

_SRC = Path(__file__).resolve().parent.parent / "custom_components" / "nordic_price"
_pkg = types.ModuleType("_nplive")
_pkg.__path__ = [str(_SRC)]
sys.modules["_nplive"] = _pkg


def _load(name: str):
    spec = importlib.util.spec_from_file_location(f"_nplive.{name}", _SRC / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[f"_nplive.{name}"] = module
    spec.loader.exec_module(module)
    return module


_load("const")
_api = _load("api")

pytestmark = [pytest.mark.live, pytest.mark.asyncio]

ALL_ZONES = [("no", z) for z in ("NO1", "NO2", "NO3", "NO4", "NO5")] + [
    ("se", z) for z in ("SE1", "SE2", "SE3", "SE4")
]


@pytest.fixture
async def session():
    import aiohttp

    async with aiohttp.ClientSession() as s:
        yield s


@pytest.mark.parametrize(("country", "zone"), ALL_ZONES)
async def test_every_zone_parses_and_covers_now(session, country, zone) -> None:
    """Each zone must parse, and must contain an interval covering this moment.

    A gap here means either a stale build upstream or a field rename — both of
    which would leave a user's sensor reading `unavailable` with no clue why.
    """
    data = await _api.fetch_prices(session, country, zone)
    assert data.slots, f"{zone}: no intervals"

    now = datetime.now().astimezone()
    current = data.slot_at(now)
    assert current is not None, (
        f"{zone}: nothing covers {now.isoformat()}; "
        f"series runs {data.slots[0].start.isoformat()} → {data.slots[-1].end.isoformat()}"
    )
    assert current.total > 0
    print(f"  {zone}: {current.total} øre now  ({len(data.slots)} intervals)")


async def test_norway_price_is_at_or_below_spot(session) -> None:
    """The whole premise: after strømstøtte you pay no more than spot."""
    data = await _api.fetch_prices(session, "no", "NO1")
    current = data.slot_at(datetime.now().astimezone())
    assert current is not None
    assert current.total <= current.spot, (
        f"after-support {current.total} exceeds spot {current.spot}"
    )


async def test_sweden_reduced_tax_is_cheaper_than_full(session) -> None:
    full = await _api.fetch_prices(session, "se", "SE1")
    reduced = await _api.fetch_prices(session, "se", "SE1", reduced_tax=True)
    now = datetime.now().astimezone()
    a, b = full.slot_at(now), reduced.slot_at(now)
    assert a and b
    assert b.total < a.total, f"reduced {b.total} not below full {a.total}"
    print(f"  SE1 full {a.total} vs reduced {b.total} øre")


async def test_norwegian_grid_tariff_resolves(session) -> None:
    data = await _api.fetch_prices(session, "no", "NO1", grid_company="elvia")
    assert data.grid_name, "grid company name missing"
    now = datetime.now().astimezone()
    current = data.grid_at(now)
    assert current is not None, "no grid tariff covers now"
    assert current.ore > 0
    change = data.next_grid_change(now)
    when = change.start.isoformat() if change else "none"
    print(f"  {data.grid_name}: {current.ore} øre now, next change {when}")


async def test_unknown_grid_company_does_not_kill_the_prices(session) -> None:
    """A bad company id must degrade to prices-only, never take the entry down."""
    data = await _api.fetch_prices(session, "no", "NO1", grid_company="finnesikke")
    assert data.slots, "prices lost because the grid lookup failed"
    assert data.grid == []
