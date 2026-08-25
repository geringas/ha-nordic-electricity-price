"""Thin client for the two price APIs, plus the Norwegian grid-tariff API.

Everything here returns plain dataclasses in a single normalised shape. The
mapping between each market's field names and that shape lives in const.FIELDS.

Two things are deliberate:

* Timestamps are parsed with their UTC offset intact and compared as instants,
  never as clock-hour indexes. The two nights a year the clocks change have 23
  or 25 hours (92 or 100 quarters), and index arithmetic silently picks the
  wrong interval on exactly those nights.
* `now()` is resolved by scanning the series for the interval containing the
  current instant. We never assume the list starts at midnight, and never
  assume a fixed interval length — Norway is hourly, Sweden quarter-hourly, and
  the same code has to serve both.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime

from aiohttp import ClientError, ClientSession, ClientTimeout

from .const import API_BASE, COUNTRY_SE, FIELDS

_LOGGER = logging.getLogger(__name__)

TIMEOUT = ClientTimeout(total=30)


class NordicPriceError(Exception):
    """Raised when the upstream API cannot be read."""


@dataclass(frozen=True, slots=True)
class Slot:
    """One settlement interval — an hour in Norway, a quarter in Sweden."""

    start: datetime
    end: datetime
    total: float
    spot: float
    tomorrow: bool

    def covers(self, moment: datetime) -> bool:
        return self.start <= moment < self.end


@dataclass(frozen=True, slots=True)
class GridSlot:
    """One hour of the grid tariff (nettleie). Norway only."""

    start: datetime
    end: datetime
    ore: float
    period: str | None

    def covers(self, moment: datetime) -> bool:
        return self.start <= moment < self.end


@dataclass(slots=True)
class PriceData:
    """A market's prices for today and, once published, tomorrow."""

    slots: list[Slot]
    raw: dict
    grid: list[GridSlot]
    grid_name: str | None = None

    def slot_at(self, moment: datetime) -> Slot | None:
        return next((s for s in self.slots if s.covers(moment)), None)

    def grid_at(self, moment: datetime) -> GridSlot | None:
        return next((g for g in self.grid if g.covers(moment)), None)

    def next_grid_change(self, moment: datetime) -> GridSlot | None:
        """The first upcoming hour whose tariff differs from the current one.

        The search continues into tomorrow's plan where the API supplies it —
        without that, the field would be empty for the whole final hour of the
        day, which is exactly when an automation is waiting for the night rate
        to start at midnight.
        """
        current = self.grid_at(moment)
        if current is None:
            return None
        for slot in self.grid:
            if slot.start >= current.end and slot.ore != current.ore:
                return slot
        return None

    def today(self) -> list[Slot]:
        return [s for s in self.slots if not s.tomorrow]

    def tomorrow(self) -> list[Slot]:
        return [s for s in self.slots if s.tomorrow]


def _parse(value: str) -> datetime:
    """ISO 8601 with offset. Never discard the offset — see module docstring."""
    return datetime.fromisoformat(value)


async def _get_json(session: ClientSession, url: str) -> dict:
    try:
        async with session.get(url, timeout=TIMEOUT) as response:
            if response.status != 200:
                raise NordicPriceError(f"{url} returned HTTP {response.status}")
            return await response.json()
    except ClientError as err:
        raise NordicPriceError(f"could not reach {url}: {err}") from err


async def fetch_prices(
    session: ClientSession,
    country: str,
    zone: str,
    *,
    reduced_tax: bool = False,
    grid_company: str | None = None,
) -> PriceData:
    """Fetch prices, and the grid tariff too when a company is configured."""
    base = API_BASE[country]
    fields = FIELDS[country]
    raw = await _get_json(session, f"{base}/v1/{zone}")

    total_key = fields["total"]
    if country == COUNTRY_SE and reduced_tax:
        # The reduction follows the municipality, not the price zone, so it
        # cannot be derived from the zone — the user has to tell us.
        total_key = fields["total_reduced"]

    entries = raw.get(fields["series"]) or []
    if not entries:
        raise NordicPriceError(f"{zone}: upstream returned no price intervals")

    slots = [
        Slot(
            start=_parse(entry["start"]),
            end=_parse(entry["end"]),
            total=float(entry[total_key]),
            spot=float(entry[fields["spot"]]),
            tomorrow=bool(entry.get(fields["flag"], False)),
        )
        for entry in entries
    ]

    grid: list[GridSlot] = []
    grid_name: str | None = None
    if grid_company:
        grid, grid_name = await _fetch_grid(session, base, grid_company)

    return PriceData(slots=slots, raw=raw, grid=grid, grid_name=grid_name)


async def _fetch_grid(
    session: ClientSession, base: str, company: str
) -> tuple[list[GridSlot], str | None]:
    """Grid tariff for one company. A failure here must not kill the prices.

    Under Norgespris the spot price is fixed, which makes the grid tariff the
    thing worth automating on — but it is still the secondary sensor, and an
    outage in it should not take the price sensors down with it.
    """
    try:
        raw = await _get_json(session, f"{base}/v1/nettleie/{company}")
    except NordicPriceError as err:
        _LOGGER.warning("Grid tariff for %s unavailable, continuing without: %s", company, err)
        return [], None

    slots: list[GridSlot] = []
    for day in ("today", "tomorrow"):
        block = raw.get(day) or {}
        for entry in block.get("series") or []:
            slots.append(
                GridSlot(
                    start=_parse(entry["start"]),
                    end=_parse(entry["end"]),
                    ore=float(entry["ore_per_kwh"]),
                    period=entry.get("periode"),
                )
            )
    return slots, raw.get("name")


async def fetch_grid_companies(session: ClientSession) -> dict[str, str]:
    """Every Norwegian grid company, as {id: display name}, for the config flow."""
    raw = await _get_json(session, f"{API_BASE['no']}/v1/nettleie")
    companies = raw.get("companies") or []
    return {c["id"]: c.get("name") or c["id"] for c in companies}
